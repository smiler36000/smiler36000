import { useCallback, useEffect, useState } from "react"
import { AlertCircle, Check, Copy, KeyRound, Loader2, Shield, Ticket, UserX, UserCheck, X } from "lucide-react"
import { api, errorMessage, type AccountRow, type InviteRow } from "../api"
import { useAuth } from "../components/auth"
import { Badge, Button, Card, Input, PageHeader } from "../components/ui"

const fmt = (iso: string | null) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—")

export const Account = () => {
  const { enabled, user } = useAuth()
  if (!enabled) {
    return (
      <div className="pb-10">
        <PageHeader title="Account" subtitle="ClipPilot is running in desktop mode on this computer." />
        <Card>
          <p className="text-sm text-slate-300">There's nothing to sign in to: everything here is yours.</p>
          <p className="text-sm text-slate-500 mt-2">Accounts, sign-in and invites switch on when ClipPilot runs as a server
            (<code className="text-slate-300">CLIPPILOT_AUTH=on</code>). See DEPLOYMENT_READINESS.md.</p>
        </Card>
      </div>
    )
  }
  return (
    <div className="pb-10 space-y-6">
      <PageHeader title="Account" subtitle={<>Signed in as <span className="text-slate-200">{user?.username}</span>
        {user?.role === "admin" && <Badge variant="accent" className="ml-2">administrator</Badge>}</>} />
      <PasswordCard />
      {user?.role === "admin" && <><InvitesCard /><UsersCard /></>}
    </div>
  )
}

const PasswordCard = () => {
  const { minPassword } = useAuth()
  const [cur, setCur] = useState("")
  const [next, setNext] = useState("")
  const [again, setAgain] = useState("")
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (next !== again) return setMsg({ ok: false, text: "The new passwords don't match." })
    setBusy(true)
    try {
      await api.changePassword(cur, next)
      setMsg({ ok: true, text: "Password changed. Other browsers signed in to this account were signed out." })
      setCur(""); setNext(""); setAgain("")
    } catch (err) {
      setMsg({ ok: false, text: errorMessage(err) })
    } finally {
      setBusy(false)
    }
  }
  return (
    <Card>
      <h2 className="text-sm font-semibold text-slate-100 mb-4 flex items-center gap-2"><KeyRound className="w-4 h-4" /> Change password</h2>
      <form onSubmit={submit} className="max-w-sm">
        <Input label="Current password" type="password" value={cur} onChange={(e) => setCur(e.target.value)} autoComplete="current-password" required />
        <Input label="New password" type="password" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" required
          helper={`At least ${minPassword} characters.`} />
        <Input label="New password again" type="password" value={again} onChange={(e) => setAgain(e.target.value)} autoComplete="new-password" required />
        {msg && <p className={`text-sm mb-3 ${msg.ok ? "text-emerald-300" : "text-red-300"}`}>{msg.text}</p>}
        <Button type="submit" variant="secondary" disabled={busy} leftIcon={busy ? <Loader2 className="w-4 h-4 animate-spin" /> : undefined}>Change password</Button>
      </form>
    </Card>
  )
}

const STATUS_VARIANT = { open: "success", used: "default", revoked: "secondary", expired: "warning" } as const

const InvitesCard = () => {
  const [rows, setRows] = useState<InviteRow[] | null>(null)
  const [note, setNote] = useState("")
  const [days, setDays] = useState(14)
  const [code, setCode] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const load = useCallback(() => { api.listInvites().then(setRows).catch((e) => setError(errorMessage(e))) }, [])
  useEffect(() => { load() }, [load])
  const create = async () => {
    try {
      const r = await api.createInvite(note, days)
      setCode(r.code); setCopied(false); setNote("")
      load()
    } catch (e) {
      setError(errorMessage(e))
    }
  }
  return (
    <Card>
      <h2 className="text-sm font-semibold text-slate-100 mb-1 flex items-center gap-2"><Ticket className="w-4 h-4" /> Invites</h2>
      <p className="text-xs text-slate-500 mb-4">New accounts need a single-use code from you. Share it privately; it's shown only once.</p>
      <div className="flex flex-wrap items-end gap-2 mb-4">
        <div className="flex-1 min-w-[200px]"><Input label="Note (who it's for)" value={note} onChange={(e) => setNote(e.target.value)} className="!mb-0" /></div>
        <div className="w-32"><Input label="Valid for (days)" type="number" min={0} max={365} value={days}
          onChange={(e) => setDays(Number(e.target.value))} /></div>
        <div className="mb-4"><Button variant="primary" onClick={create}>Create invite</Button></div>
      </div>
      {code && (
        <div className="mb-4 p-3 rounded-xl border border-emerald-400/30 bg-emerald-500/10 flex flex-wrap items-center gap-3">
          <code className="text-emerald-200 text-sm break-all">{code}</code>
          <Button size="sm" variant="secondary" leftIcon={copied ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
            onClick={async () => { try { await navigator.clipboard.writeText(code); setCopied(true) } catch { /* select manually */ } }}>
            {copied ? "Copied" : "Copy"}</Button>
          <span className="text-xs text-emerald-200/70">Save it now. It can't be shown again.</span>
        </div>
      )}
      {error && <p className="text-sm text-red-300 mb-3 flex gap-2"><AlertCircle className="w-4 h-4" />{error}</p>}
      {rows && rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="text-slate-500 text-left"><tr><th className="py-1.5 pr-3">Code</th><th className="pr-3">Note</th><th className="pr-3">Status</th>
              <th className="pr-3">Expires</th><th className="pr-3">Used by</th><th /></tr></thead>
            <tbody className="text-slate-300">
              {rows.map((r) => (
                <tr key={r.id} className="border-t border-white/[0.05]">
                  <td className="py-1.5 pr-3 font-mono">{r.hint}</td><td className="pr-3">{r.note || "—"}</td>
                  <td className="pr-3"><Badge variant={STATUS_VARIANT[r.status]}>{r.status}</Badge></td>
                  <td className="pr-3">{r.expires_at ? fmt(r.expires_at) : "never"}</td><td className="pr-3">{r.used_by || "—"}</td>
                  <td className="text-right">{r.status === "open" && (
                    <Button size="sm" variant="ghost" leftIcon={<X className="w-3.5 h-3.5" />}
                      onClick={() => api.revokeInvite(r.id).then(load).catch((e) => setError(errorMessage(e)))}>Revoke</Button>)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  )
}

const UsersCard = () => {
  const { user } = useAuth()
  const [rows, setRows] = useState<AccountRow[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const load = useCallback(() => { api.listUsers().then(setRows).catch((e) => setError(errorMessage(e))) }, [])
  useEffect(() => { load() }, [load])
  const toggle = async (r: AccountRow) => {
    if (!r.disabled && !confirm(`Disable ${r.username}? They're signed out at once and can't sign in. Their projects are kept.`)) return
    try { await api.setUserDisabled(r.id, !r.disabled); load() } catch (e) { setError(errorMessage(e)) }
  }
  return (
    <Card>
      <h2 className="text-sm font-semibold text-slate-100 mb-1 flex items-center gap-2"><Shield className="w-4 h-4" /> Accounts</h2>
      <p className="text-xs text-slate-500 mb-4">Each account sees only its own projects, clips and exports — administrators too.</p>
      {error && <p className="text-sm text-red-300 mb-3">{error}</p>}
      {!rows ? <Loader2 className="w-4 h-4 animate-spin text-slate-400" /> : (
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="text-slate-500 text-left"><tr><th className="py-1.5 pr-3">User</th><th className="pr-3">Role</th><th className="pr-3">Status</th>
              <th className="pr-3">Last sign-in</th><th className="pr-3">Signed-in browsers</th><th /></tr></thead>
            <tbody className="text-slate-300">
              {rows.map((r) => (
                <tr key={r.id} className="border-t border-white/[0.05]">
                  <td className="py-1.5 pr-3">{r.username}</td><td className="pr-3">{r.role}</td>
                  <td className="pr-3">{r.disabled ? <Badge variant="error">disabled</Badge> : !r.has_password ? <Badge variant="warning">no password</Badge> : <Badge variant="success">active</Badge>}</td>
                  <td className="pr-3">{fmt(r.last_login_at)}</td><td className="pr-3">{r.active_sessions}</td>
                  <td className="text-right">{r.id !== user?.id && (
                    <Button size="sm" variant="ghost" leftIcon={r.disabled ? <UserCheck className="w-3.5 h-3.5" /> : <UserX className="w-3.5 h-3.5" />}
                      onClick={() => toggle(r)}>{r.disabled ? "Enable" : "Disable"}</Button>)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  )
}
