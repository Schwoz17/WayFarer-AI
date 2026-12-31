// Evaluation log, in memory only (no user data stored, frames never kept).
// "Export log" downloads it as CSV, with the same idea as tests/eval_log.csv in v1.
export class EvalLog {
  constructor() { this.rows = []; this.t0 = Date.now(); }
  add(row) { this.rows.push({ t: new Date().toISOString(), ...row }); if (this.rows.length > 5000) this.rows.shift(); }
  stats() {
    const lat = this.rows.filter((r) => r.type === "alert" && Number.isFinite(r.latency_ms)).map((r) => r.latency_ms).sort((a, b) => a - b);
    const q = (p) => (lat.length ? lat[Math.min(lat.length - 1, Math.floor(p * lat.length))] : null);
    return { alerts: lat.length, medianLatency: q(0.5), p90Latency: q(0.9) };
  }
  toCSV() {
    const cols = ["t", "type", "kind", "side", "urgency", "approaching", "latency_ms", "text"];
    const esc = (v) => (v == null ? "" : /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v));
    return [cols.join(","), ...this.rows.map((r) => cols.map((c) => esc(r[c])).join(","))].join("\n");
  }
  download() {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([this.toCSV()], { type: "text/csv" }));
    a.download = `wayfarer_eval_${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.csv`;
    a.click();
  }
}
