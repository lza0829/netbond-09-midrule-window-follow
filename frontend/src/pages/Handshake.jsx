import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Handshake() {
  const [rows, setRows] = useState([]);
  const [sessions, setSessions] = useState([]);
  const [sessionId, setSessionId] = useState("");
  const [err, setErr] = useState("");
  const [receipt, setReceipt] = useState(null);
  const load = () => Promise.all([api("/握手轨"), api("/配网闸")]).then(([h, s]) => { setRows(h); setSessions(s); if (!sessionId && s[0]) setSessionId(String(s[0].id)); }).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  const step = (ok) =>
    api("/握手轨/推进一步", { method: "POST", body: JSON.stringify({ session_id: Number(sessionId), ok, detail: ok ? undefined : "人为失败" }) })
      .then(() => { setReceipt(null); return load(); })
      .catch((e) => {
        let msg = String(e.message || e);
        try {
          const parsed = JSON.parse(msg);
          if (parsed && parsed.因由) setReceipt(parsed);
        } catch { /* not JSON */ }
        setErr(msg);
      });
  return (
    <div className="panel">
      <h2>握手轨</h2>
      <div className="row">
        <select value={sessionId} onChange={(e) => setSessionId(e.target.value)}>
          {sessions.map((s) => <option key={s.id} value={s.id}>会话{s.id} · {s.status}</option>)}
        </select>
        <button onClick={() => step(true)}>推进一步</button>
        <button className="warn" onClick={() => step(false)}>故意失败</button>
      </div>
      {receipt && (
        <div className="err">
          到期禁握回执：{receipt.说明}（因由 {receipt.因由} · 有效{receipt.有效窗秒}s · {receipt.窗来源} · 到期{receipt.到期时刻}）
        </div>
      )}
      {err && !receipt && <div className="err">{err}</div>}
      <table>
        <thead><tr><th>编号</th><th>会话</th><th>步号</th><th>结果</th><th>时间</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td className="mono">{r.id}</td>
              <td className="mono">{r.session_id}</td>
              <td className="mono">{r.step_no}</td>
              <td><span className={"pill" + (r.result === "失败" ? " bad" : "")}>{r.result}</span></td>
              <td className="mono">{r.at}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
