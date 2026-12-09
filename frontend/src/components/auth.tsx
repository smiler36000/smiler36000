import { createContext, useCallback, useContext, useEffect, useState } from "react"
import { AlertCircle, KeyRound, Loader2, LogIn, Ticket, Play } from "lucide-react"
import { api, errorMessage, type AuthStatus, type AuthUser } from "../api"
import { Button, cx, Input } from "./ui"

// Desktop mode (CLIPPILOT_AUTH=off): auth_enabled is false, the app opens as
// before. Server mode: the app is shown only after signing in.

interface AuthCtx {
  enabled: boolean
  user: AuthUser | null
  minPassword: number
  signOut: () => Promise<void>
}

const Ctx = createContext<AuthCtx>({ enabled: false, user: null, minPassword: 10, signOut: async () => undefined })
export const useAuth = () => useContext(Ctx)

export const AuthGate = ({ children }: { children: React.ReactNode }) => {
  const [status, setStatus] = useState<AuthStatus | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    api.authStatus()
      .then((s) => { setStatus(s); setError(null) })
      .catch((e) => setError(errorMessage(e)))
  }, [])

  useEffect(() => { load() }, [load])
  useEffect(() => {
    const onOut = () => setStatus((s) => (s && s.auth_enabled ? { ...s, user: null } : s))
    window.addEventListener("clippilot:signed-out", onOut)
    return () => window.removeEventListener("clippilot:signed-out", onOut)
  }, [])

  const signOut = async () => {
    try { await api.logout() } finally { setStatus((s) => (s ? { ...s, user: null } : s)) }
  }

  if (error) {
    return (
      <Centered>
        <div className="flex items-start gap-3 text-sm text-red-300"><AlertCircle className="w-5 h-5 shrink-0" />
          <div>
            <p className="font-medium">ClipPilot's server can't be reached right now.</p>
            <p className="text-red-300/80 mt-1">{error}</p>
            <Button size="sm" variant="secondary" className="mt-3" onClick={load}>Try again</Button>
          </div>
        </div>
      </Centered>
    )
  }
  if (!status) return <Centered><Loader2 className="w-6 h-6 animate-spin text-purple-300 mx-auto" /></Centered>
  if (status.auth_enabled && !status.user) {
    return <SignIn minPassword={status.min_password} onDone={(user) => setStatus({ ...status, user })} />
  }
  return (
    <Ctx.Provider value={{ enabled: status.auth_enabled, user: status.user, minPassword: status.min_password, signOut }}>
      {children}
    </Ctx.Provider>
  )
}

const Centered = ({ children }: { children: React.ReactNode }) => (
  <div className="min-h-screen flex items-center justify-center p-6 bg-[#0b0d12]">
    <div className="w-full max-w-sm rounded-2xl border border-white/[0.08] bg-white/[0.03] p-6">{children}</div>
  </div>
)

const SignIn = ({ minPassword, onDone }: { minPassword: number; onDone: (u: AuthUser) => void }) => {
  const [mode, setMode] = useState<"signin" | "invite">("signin")
  const [username, setUsername] = useState("")
  const [password, setPassword] = useState("")
  const [code, setCode] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const r = mode === "signin" ? await api.login(username, password) : await api.register(code, username, password)
      onDone(r.user)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Centered>
      <div className="flex items-center gap-2 mb-5">
        <div className="w-8 h-8 rounded-lg bg-brand-gradient flex items-center justify-center"><Play className="w-4 h-4 text-white fill-white" /></div>
        <span className="text-lg font-semibold text-white">ClipPilot</span>
      </div>
      <div className="flex gap-1 p-1 mb-5 rounded-xl bg-white/[0.04] border border-white/[0.06]">
        {([["signin", "Sign in", LogIn], ["invite", "I have an invite", Ticket]] as const).map(([id, label, Icon]) => (
          <button key={id} type="button" onClick={() => { setMode(id); setError(null) }}
            className={cx("flex-1 flex items-center justify-center gap-1.5 py-1.5 rounded-lg text-xs font-medium",
              mode === id ? "bg-white/[0.1] text-white" : "text-slate-400 hover:text-white")}>
            <Icon className="w-3.5 h-3.5" />{label}
          </button>
        ))}
      </div>
      <form onSubmit={submit}>
        {mode === "invite" && (
          <Input label="Invite code" value={code} onChange={(e) => setCode(e.target.value)} autoComplete="off" required
            helper="Ask the person who runs this ClipPilot for a code." />
        )}
        <Input label="Username" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required
          helper={mode === "invite" ? "3-32 characters: lowercase letters, digits, . _ -" : undefined} />
        <Input label="Password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required
          autoComplete={mode === "signin" ? "current-password" : "new-password"}
          helper={mode === "invite" ? `At least ${minPassword} characters.` : undefined} />
        {error && <p className="mb-3 text-sm text-red-300 flex gap-2"><AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />{error}</p>}
        <Button type="submit" variant="gradient" className="w-full" disabled={busy}
          leftIcon={busy ? <Loader2 className="w-4 h-4 animate-spin" /> : mode === "signin" ? <KeyRound className="w-4 h-4" /> : <Ticket className="w-4 h-4" />}>
          {mode === "signin" ? "Sign in" : "Create my account"}
        </Button>
      </form>
    </Centered>
  )
}
