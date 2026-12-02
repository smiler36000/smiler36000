import React from "react"
import { BrowserRouter, Routes, Route } from "react-router-dom"
import { Layout } from "./components/layout"
import { Dashboard } from "./pages/Dashboard"
import { Upload } from "./pages/Upload"
import { ClipFinder } from "./pages/ClipFinder"
import { ClipEditor } from "./pages/ClipEditor"
import { Export } from "./pages/Export"
import { Settings } from "./pages/Settings"

function App() {
  return (
    <BrowserRouter>
      <Layout>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/upload" element={<Upload />} />
          <Route path="/clip-finder" element={<ClipFinder />} />
          <Route path="/clip-editor" element={<ClipEditor />} />
          <Route path="/export" element={<Export />} />
          <Route path="/settings" element={<Settings />} />
        </Routes>
      </Layout>
    </BrowserRouter>
  )
}

export default App