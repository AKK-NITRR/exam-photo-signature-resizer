import { useCallback, useEffect, useState } from "react";
import Cropper from "react-easy-crop";
import { createJob, getExams, loadConfig, uploadToS3, waitForJob } from "./api.js";

const MAX_BYTES = 10 * 1024 * 1024;
const DOC_TYPES = ["photo", "signature"];
const DOC_LABEL = { photo: "Photograph", signature: "Signature" };
const CATEGORIES = [
  { id: "exam", label: "Exams", sub: "IBPS · SSC · UPSC", field: "Examination" },
  { id: "passport_visa", label: "Passport & visa", sub: "PASSPORT · US VISA · OCI", field: "Service" },
  { id: "id", label: "ID cards", sub: "PAN · DRIVING LICENCE", field: "Document" },
];
const VERIFY_TEXT = {
  official: "checked against the official notice",
  "official-summary": "from an official source summary · double-check",
  placeholder: "unverified placeholder",
};
const STATUS_TEXT = {
  UPLOADING: "Uploading…",
  AWAITING_UPLOAD: "Waiting for upload…",
  PROCESSING: "Checking and resizing…",
  DONE: "Ready to download.",
  FAILED: "Could not process this file.",
};

// Same KB window the backend uses: min in KiB, max in kB, so the file passes either definition.
function inRange(r) {
  return r.sizeBytes >= Number(r.minKb) * 1024 && r.sizeBytes <= Number(r.maxKb) * 1000;
}

function kbText(spec) {
  return Number(spec.minKb) > 0 ? `${spec.minKb}–${spec.maxKb} KB` : `up to ${spec.maxKb} KB`;
}

function formatSize(bytes) {
  return bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.round(bytes / 1024)} KB`;
}

export default function App() {
  const [exams, setExams] = useState([]);
  const [category, setCategory] = useState("exam");
  const [examId, setExamId] = useState("");
  const [docType, setDocType] = useState("photo");
  const [files, setFiles] = useState({}); // { photo: File, signature: File }
  const [fileUrl, setFileUrl] = useState("");
  const [jobs, setJobs] = useState({}); // { photo: job, signature: job }
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [adjusting, setAdjusting] = useState(false);
  const [dragging, setDragging] = useState(false);

  useEffect(() => {
    loadConfig()
      .then(getExams)
      .then((list) => {
        setExams(list);
        const first = list.find((e) => e.category === "exam") || list[0];
        if (first) { setCategory(first.category || "exam"); setExamId(first.examId); }
      })
      .catch((e) => setError(e.message));
  }, []);

  const file = files[docType];
  const job = jobs[docType];

  useEffect(() => {
    if (!file) {
      setFileUrl("");
      return undefined;
    }
    const url = URL.createObjectURL(file);
    setFileUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  const exam = exams.find((e) => e.examId === examId);
  const spec = exam?.[docType];
  const services = exams.filter((e) => (e.category || "exam") === category);
  const docTypes = exam ? DOC_TYPES.filter((t) => exam[t]) : DOC_TYPES;
  const cat = CATEGORIES.find((c) => c.id === category) || CATEGORIES[0];

  // Keep the selected document type valid for the selected service (SSC: signature only).
  useEffect(() => {
    if (exam && !exam[docType]) setDocType(DOC_TYPES.find((t) => exam[t]));
  }, [exam, docType]);

  function selectService(id) {
    setExamId(id);
    setJobs({}); // keep the chosen files: the same photo is often resized for several forms
    setError("");
    setAdjusting(false);
  }

  function selectCategory(id) {
    setCategory(id);
    const first = exams.find((e) => (e.category || "exam") === id);
    selectService(first ? first.examId : "");
  }

  function setJob(value) {
    setJobs((j) => ({ ...j, [docType]: value }));
  }

  function chooseFile(f) {
    setError("");
    setAdjusting(false);
    setJob(null);
    if (!f) return;
    if (!["image/jpeg", "image/png"].includes(f.type)) {
      setError("Choose a JPEG or PNG image. (iPhone: set Camera › Formats › Most Compatible.)");
      return;
    }
    if (f.size > MAX_BYTES) {
      setError("That file is larger than 10 MB.");
      return;
    }
    setFiles((fs) => ({ ...fs, [docType]: f }));
  }

  function onDrop(e) {
    e.preventDefault();
    setDragging(false);
    if (!busy) chooseFile(e.dataTransfer.files?.[0]);
  }

  async function process(crop) {
    setBusy(true);
    setError("");
    setAdjusting(false);
    try {
      setJob({ status: "UPLOADING" });
      const { jobId, upload } = await createJob({ examId, docType, contentType: file.type, crop });
      await uploadToS3(upload, file);
      setJob({ status: "PROCESSING" });
      await waitForJob(jobId, setJob);
    } catch (e) {
      setJob(null);
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <main>
        <div className="wrap">
          <div className="sheet">
            <header className="head">
              <div className="title">
                <small>Photo &amp; signature preparation</small>
                <h1>Document Photo &amp; Signature Resizer</h1>
              </div>
              <div className="formno mono">FREE&nbsp;TOOL<b>EXAMS · PASSPORT · IDs</b></div>
            </header>
            <p className="sub">
              Pick a form, attach your photo or signature, and get a file that meets its pixel, KB and
              format rules. Files are deleted within 24 hours.
            </p>

            <div className="tabs" role="tablist" aria-label="Category">
              {CATEGORIES.map((c) => (
                <button key={c.id} type="button" role="tab" aria-selected={category === c.id}
                  className="tab" disabled={busy} onClick={() => selectCategory(c.id)}>
                  {c.label}<small className="mono">{c.sub}</small>
                </button>
              ))}
            </div>

            <div className="grid">
              <div>
                <div className="row">
                  <div className="lbl" id="svc-lbl"><b>01</b>{cat.field}</div>
                  {/* Pills, not a <select>: macOS draws native pop-ups as see-through glass. */}
                  {!exams.length && <span className="rules">Loading…</span>}
                  {services.length > 0 && (
                    <div className="pills" role="radiogroup" aria-labelledby="svc-lbl">
                      {services.map((e) => (
                        <button key={e.examId} type="button" role="radio" aria-checked={examId === e.examId}
                          className="pill" title={e.name} disabled={busy} onClick={() => selectService(e.examId)}>
                          {e.shortName || e.name}
                        </button>
                      ))}
                    </div>
                  )}
                  {exam && <div className="fullname">{exam.name}</div>}
                </div>

                <div className="row">
                  <div className="lbl" id="doc-lbl"><b>02</b>Document type</div>
                  <div className="boxes" role="radiogroup" aria-labelledby="doc-lbl">
                    {docTypes.map((t) => (
                      <button key={t} type="button" role="radio" aria-checked={docType === t}
                        className="box" disabled={busy}
                        onClick={() => { setDocType(t); setError(""); setAdjusting(false); }}>
                        <i aria-hidden="true">{docType === t ? "✓" : ""}</i>{DOC_LABEL[t]}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="row">
                  <div className="lbl"><b>03</b>Requirements</div>
                  <div className="rules mono">
                    {spec ? (
                      <>
                        <span>{spec.width} × {spec.height} px</span> · <span>{kbText(spec)}</span>
                        {" · "}<span>{spec.format}</span>
                        {spec.dpi ? <> · <span>{spec.dpi} DPI</span></> : null}
                        {spec.fileName ? <> · file <span>{spec.fileName}.jpg</span></> : null}
                        <em className={`verify ${exam.verification || "placeholder"}`} title={exam.source || exam.verifyAt}>
                          {VERIFY_TEXT[exam.verification || (exam.verified ? "official" : "placeholder")]}
                          {exam.checkedOn ? ` (${exam.checkedOn})` : ""}
                        </em>
                      </>
                    ) : "—"}
                  </div>
                  {exam && (exam.notes?.length > 0 || spec?.notes?.length > 0) && (
                    <ul className="notes">
                      {[...(exam.notes || []), ...(spec?.notes || [])].map((n) => <li key={n}>{n}</li>)}
                    </ul>
                  )}
                </div>

                <div className="row">
                  <div className="lbl"><b>04</b>Attach file</div>
                  <label className={`file${dragging ? " drag" : ""}${busy ? " off" : ""}`}
                    onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
                    onDragLeave={() => setDragging(false)} onDrop={onDrop}>
                    <input type="file" accept="image/jpeg,image/png" disabled={busy}
                      onChange={(e) => { chooseFile(e.target.files?.[0]); e.target.value = ""; }} />
                    <span aria-hidden="true">📎</span>
                    {file ? (
                      <span><b>{file.name}</b> · {formatSize(file.size)} — drop or click to replace</span>
                    ) : (
                      <span>
                        <b>Choose your {docType}</b> or drop it here
                        <br /><small>
                          {docType === "photo" ? "JPEG or PNG, up to 10 MB" : "Dark pen on plain white paper · JPEG or PNG"}
                        </small>
                      </span>
                    )}
                  </label>
                </div>

                <div className="btns">
                  <button type="button" className="btn" disabled={!file || !spec || busy} onClick={() => process()}>
                    {busy ? "Working…" : `Resize ${docType}`}
                  </button>
                  <button type="button" className="btn ghost" disabled={!file || !spec || busy}
                    onClick={() => setAdjusting(true)}>
                    Adjust crop
                  </button>
                </div>
                {error && <p className="error" role="alert">{error}</p>}
              </div>

              <div className="affix">
                {docTypes.map((t) => (
                  <Slot key={t} type={t} job={jobs[t]} spec={exam?.[t]} active={docType === t} />
                ))}
              </div>
            </div>

            {job && (
              <div className="remarks" aria-live="polite">
                <div>
                  <div className="lbl">Remarks · {DOC_LABEL[docType]}</div>
                  <ul>
                    <li className={job.status === "FAILED" ? "bad" : ""}>{STATUS_TEXT[job.status] || job.status}</li>
                    {job.status === "FAILED" && job.error && <li className="bad">{job.error}</li>}
                    {job.status === "DONE" && (
                      <li>
                        {job.result.widthPx} × {job.result.heightPx} px · {Number(job.result.sizeKb)} KB
                        {" "}(allowed {Number(job.result.minKb)}–{Number(job.result.maxKb)} KB)
                      </li>
                    )}
                    {job.warnings?.map((w) => <li key={w} className="warn">{w}</li>)}
                  </ul>
                </div>
                {job.status === "DONE" && (
                  <a className="btn dl" href={job.result.downloadUrl}>⬇ Download</a>
                )}
              </div>
            )}

            <p className="decl">
              <i aria-hidden="true">✓</i>
              Always verify the size, dimensions and format against the official notification or guide
              before uploading. Rules change between notifications and the values here may be out of date.
            </p>
          </div>
        </div>
      </main>

      <SiteBar />

      {adjusting && spec && fileUrl && (
        <ManualCrop imageUrl={fileUrl} aspect={spec.width / spec.height} docType={docType}
          onCancel={() => setAdjusting(false)} onApply={(crop) => process(crop)} />
      )}
    </>
  );
}

const EMAIL = "akkhare003.mtech2025@it.nitrr.ac.in";

// mailto: links do nothing when no mail app is set up, so show the address with a Copy button.
function SiteBar() {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(EMAIL);
    } catch {
      const t = document.createElement("textarea");
      t.value = EMAIL;
      document.body.appendChild(t);
      t.select();
      document.execCommand("copy");
      t.remove();
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  return (
    <footer className="sitebar">
      <div className="in">
        <div className="av" aria-hidden="true">AK</div>
        <div className="who">
          <b>Built by Aman Kumar Khare</b>
          <span>M.Tech (IT) · NIT Raipur</span>
        </div>
        <nav>
          <span className="email">
            <span className="mail-ico" aria-hidden="true">✉</span>
            <span className="sr-only">Email: </span>
            <span className="addr">{EMAIL}</span>
            <button type="button" className="copy" onClick={copy}
              aria-label={copied ? "Email copied" : "Copy email address"}
              title={copied ? "Copied" : "Copy email"}>{copied ? "✓" : "⧉"}</button>
          </span>
          <a href="https://github.com/AKK-NITRR" target="_blank" rel="noopener noreferrer">GitHub ↗</a>
        </nav>
      </div>
    </footer>
  );
}

// The photo box / signature line on the right of the sheet.
function Slot({ type, job, spec, active }) {
  const r = job?.status === "DONE" ? job.result : null;
  const ratio = spec ? `${spec.width} / ${spec.height}` : type === "photo" ? "200 / 230" : "140 / 60";
  let stamp = null;
  if (r) stamp = inRange(r) ? ["ACCEPTED", "within limits", ""] : ["CHECK", "size out of range", " warn"];
  else if (job?.status === "FAILED") stamp = ["REJECTED", "see remarks", ""];

  return (
    <div className={`slot ${type}${active ? " active" : ""}`}>
      <div className="frame" style={{ aspectRatio: ratio }}>
        {r ? (
          <img src={r.previewUrl} alt={`Processed ${type}`} />
        ) : job && job.status !== "FAILED" ? (
          <span className="pending">{STATUS_TEXT[job.status]}</span>
        ) : type === "photo" ? (
          <svg className="ghost-art" viewBox="0 0 90 100" aria-hidden="true">
            <circle cx="45" cy="40" r="20" /><path d="M10 100c4-28 66-28 70 0" />
          </svg>
        ) : (
          <span className="pending">sign here</span>
        )}
      </div>
      <div className="cap">{type === "photo" ? "Photograph" : "Signature of candidate"}</div>
      <div className="meta mono">
        {r ? `${r.widthPx}×${r.heightPx} · ${Number(r.sizeKb)} KB` : spec ? `${spec.width}×${spec.height} px` : " "}
      </div>
      {stamp && (
        <div className={`stamp${stamp[2]}`}>{stamp[0]}<small>{stamp[1]}</small></div>
      )}
    </div>
  );
}

function ManualCrop({ imageUrl, aspect, docType, onCancel, onApply }) {
  const [crop, setCrop] = useState({ x: 0, y: 0 });
  const [zoom, setZoom] = useState(1);
  const [pixels, setPixels] = useState(null);
  const onComplete = useCallback((_, areaPixels) => setPixels(areaPixels), []);

  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onCancel();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onCancel]);

  return (
    <div className="modal" role="dialog" aria-modal="true" aria-label="Adjust crop">
      <div className="modal-body">
        <div className="lbl">Adjust crop</div>
        <div className="crop-area">
          <Cropper image={imageUrl} crop={crop} zoom={zoom} aspect={aspect}
            minZoom={0.5} restrictPosition={false}
            onCropChange={setCrop} onZoomChange={setZoom} onCropComplete={onComplete} />
        </div>
        <label className="zoom">
          <span>Zoom</span>
          <input type="range" min={0.5} max={3} step={0.05} value={zoom}
            onChange={(e) => setZoom(Number(e.target.value))} />
        </label>
        <p className="hint">
          {docType === "photo"
            ? "Keep your whole head and the top of your shoulders inside the box."
            : "Keep the whole signature inside the box with a little space around it."}
        </p>
        <div className="actions">
          <button type="button" className="btn ghost" onClick={onCancel}>Cancel</button>
          <button type="button" className="btn" disabled={!pixels} onClick={() => onApply(pixels)}>
            Apply and resize
          </button>
        </div>
      </div>
    </div>
  );
}
