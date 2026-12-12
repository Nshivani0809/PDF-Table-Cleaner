"use client";

import { useRef, useState } from "react";
import { FileUp, FileSpreadsheet, FileText, CheckCircle2, Loader2, ShieldCheck, Table2, Download, X } from "lucide-react";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

type Result = {
  message: string;
  detected_table_count: number;
  removed_table: { table_number: number; original_page: number; table_on_page: number };
  remaining_tables: { table_number: number; original_page: number }[];
  excel_base64: string;
  pdf_base64: string;
};

function saveBase64(base64: string, filename: string, mime: string) {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  const url = URL.createObjectURL(new Blob([bytes], { type: mime }));
  const a = document.createElement("a");
  a.href = url; a.download = filename; a.click();
  URL.revokeObjectURL(url);
}

export default function Home() {
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [orientation, setOrientation] = useState("portrait");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<Result | null>(null);

  async function process() {
    if (!file) return;
    setBusy(true); setError(""); setResult(null);
    try {
      const body = new FormData();
      body.append("file", file);
      body.append("orientation", orientation);
      const response = await fetch(`${API}/process?orientation=${orientation}`, { method: "POST", body });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not process this PDF.");
      setResult(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="shell">
      <nav className="nav">
        <div className="brand"><span className="brandIcon"><Table2 size={21}/></span><span>PDF<span className="brandAccent">Table</span>Cleaner</span></div>
        <span className="secure"><ShieldCheck size={15}/> Files processed for this task</span>
      </nav>

      <section className="hero">
        <div className="eyebrow"><span/> SIMPLE PDF WORKFLOW</div>
        <h1>Clean your PDF.<br/><em>Keep what matters.</em></h1>
        <p className="intro">Upload a PDF, remove the second detected table across the entire document, and download your cleaned A4 PDF and Excel workbook.</p>
      </section>

      <section className="workspace">
        <div className="uploadCard">
          <div className="cardHeading"><div><h2>Upload your document</h2><p>PDF format · Maximum 20 MB</p></div><span className="step">01 / 03</span></div>
          <button className={`dropzone ${file ? "hasFile" : ""}`} onClick={() => inputRef.current?.click()} type="button">
            {file ? <><span className="fileIcon"><FileText size={27}/></span><strong>{file.name}</strong><small>{(file.size / 1024 / 1024).toFixed(2)} MB · Ready to process</small><span className="change">Choose another file</span></> :
              <><span className="uploadIcon"><FileUp size={28}/></span><strong>Drop your PDF here</strong><small>or click to browse files</small><span className="browse">Browse PDF</span></>}
          </button>
          <input ref={inputRef} type="file" accept="application/pdf,.pdf" hidden onChange={e => { const f=e.target.files?.[0]; setFile(f || null); setResult(null); setError(""); }}/>
          {file && <button className="removeFile" onClick={() => {setFile(null); setResult(null); if(inputRef.current) inputRef.current.value="";}}><X size={14}/> Remove file</button>}
          <div className="settings">
            <div><strong>PDF page size</strong><small>Choose the final A4 layout</small></div>
            <div className="toggle">
              <button className={orientation === "portrait" ? "selected" : ""} onClick={() => setOrientation("portrait")}>Portrait</button>
              <button className={orientation === "landscape" ? "selected" : ""} onClick={() => setOrientation("landscape")}>Landscape</button>
            </div>
          </div>
          <button className="process" disabled={!file || busy} onClick={process}>{busy ? <><Loader2 className="spin" size={18}/> Processing document...</> : <>Remove Table 2 <span>→</span></>}</button>
          {error && <div className="error">{error}</div>}
          {result && <div className="success"><CheckCircle2 size={18}/><div><strong>Document processed successfully</strong><small>{result.detected_table_count} tables detected · Table 2 removed from original page {result.removed_table.original_page}</small></div></div>}
        </div>

        <aside className="sideCard">
          <div className="sideTop"><span className="sideIcon"><FileSpreadsheet size={21}/></span><span className="step">AUTOMATIC PROCESS</span></div>
          <h3>Three steps.<br/>One clean result.</h3>
          <div className="steps">
            <div className="stepRow"><span>1</span><div><strong>Extract tables</strong><small>Read tables in page order across the PDF.</small></div></div>
            <div className="stepRow"><span>2</span><div><strong>Remove Table 2</strong><small>Only the second detected table is excluded.</small></div></div>
            <div className="stepRow"><span>3</span><div><strong>Export your files</strong><small>Get an A4 PDF and an Excel workbook.</small></div></div>
          </div>
          <div className="rule"><ShieldCheck size={17}/><span>All other detected tables are retained.</span></div>
        </aside>
      </section>

      {result && <section className="results">
        <div className="resultsHead"><div><div className="eyebrow"><span/> COMPLETE</div><h2>Your files are ready</h2><p>Table 2 was removed. Download either output below.</p></div><CheckCircle2 size={29} className="done"/></div>
        <div className="downloadGrid">
          <button onClick={() => saveBase64(result.pdf_base64, "cleaned-document-A4.pdf", "application/pdf")} className="downloadCard"><span className="downloadIcon pdf"><FileText/></span><span><strong>Cleaned A4 PDF</strong><small>Ready to print or share</small></span><Download className="downloadArrow"/></button>
          <button onClick={() => saveBase64(result.excel_base64, "cleaned-tables.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")} className="downloadCard"><span className="downloadIcon excel"><FileSpreadsheet/></span><span><strong>Cleaned Excel</strong><small>Editable .xlsx workbook</small></span><Download className="downloadArrow"/></button>
        </div>
        <p className="retained">Retained tables: {result.remaining_tables.map(t => `Table ${t.table_number} (page ${t.original_page})`).join(" · ") || "None"}</p>
      </section>}

      <footer><span>PDF Table Cleaner</span><span>Simple document processing</span></footer>
    </main>
  );
}