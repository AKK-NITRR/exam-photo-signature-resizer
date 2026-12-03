// Thin client for the HTTP API. The API URL comes from /config.json, which
// deploy.sh writes after `sam deploy`, so the same build works in any stack.

let apiUrl;

export async function loadConfig() {
  const res = await fetch("/config.json", { cache: "no-store" });
  const cfg = await res.json();
  apiUrl = (import.meta.env.VITE_API_URL || cfg.apiUrl || "").replace(/\/$/, "");
  if (!apiUrl) throw new Error("API URL not configured. Set apiUrl in public/config.json or VITE_API_URL.");
}

async function call(path, options) {
  const res = await fetch(apiUrl + path, options);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || `Request failed (${res.status})`);
  return body;
}

export const getExams = () => call("/exams").then((b) => b.exams);
export const getStatus = (jobId) => call(`/status/${jobId}`);

export function createJob({ examId, docType, contentType, crop }) {
  return call("/upload-url", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ examId, docType, contentType, crop }),
  });
}

// S3 pre-signed POST: policy fields first, file last (S3 ignores fields after the file).
export async function uploadToS3(upload, file) {
  const form = new FormData();
  Object.entries(upload.fields).forEach(([k, v]) => form.append(k, v));
  form.append("file", file);
  const res = await fetch(upload.url, { method: "POST", body: form });
  if (!res.ok) throw new Error(`Upload failed (${res.status})`);
}

export async function waitForJob(jobId, onUpdate, { intervalMs = 1500, timeoutMs = 90000 } = {}) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const job = await getStatus(jobId);
    onUpdate(job);
    if (job.status === "DONE" || job.status === "FAILED") return job;
    await new Promise((r) => setTimeout(r, intervalMs));
  }
  throw new Error("Processing is taking too long. Please try again.");
}
