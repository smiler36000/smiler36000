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

function App() {
  return (
    <BrowserRouter>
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
        </Routes>
      </Layout>
    </BrowserRouter>
  )
}

export default App