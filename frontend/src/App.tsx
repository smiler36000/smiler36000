import { BrowserRouter, Routes, Route } from "react-router-dom"
import { Layout } from "./components/layout"
import { Dashboard } from "./pages/Dashboard"
import { Upload } from "./pages/Upload"
import { ClipFinder } from "./pages/ClipFinder"
import { ClipEditor } from "./pages/ClipEditor"
import { Export } from "./pages/Export"
import { Settings } from "./pages/Settings"
import { AnalysisConfirm } from "./pages/AnalysisConfirm"
import { History } from "./pages/History"
import { Projects } from "./pages/Projects"
import { CreatorStudio } from "./pages/CreatorStudio"
import { Assistant } from "./pages/Assistant"
import { Thumbnails } from "./pages/Thumbnails"
import { Account } from "./pages/Account"
import { Publish } from "./pages/Publish"
import { PublishHistory } from "./pages/PublishHistory"
import { AuthGate } from "./components/auth"

function App() {
  return (
    <BrowserRouter>
      <AuthGate>
      <Layout>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/projects" element={<Projects />} />
          <Route path="/upload" element={<Upload />} />
          <Route path="/clip-finder" element={<ClipFinder />} />
          <Route path="/clip-editor" element={<ClipEditor />} />
          <Route path="/export" element={<Export />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="/analyse" element={<AnalysisConfirm />} />
          <Route path="/history" element={<History />} />
          <Route path="/studio" element={<CreatorStudio />} />
          <Route path="/assistant" element={<Assistant />} />
          <Route path="/thumbnails" element={<Thumbnails />} />
          <Route path="/account" element={<Account />} />
          <Route path="/publish" element={<Publish />} />
          <Route path="/youtube-history" element={<PublishHistory />} />
        </Routes>
      </Layout>
      </AuthGate>
    </BrowserRouter>
  )
}

export default App