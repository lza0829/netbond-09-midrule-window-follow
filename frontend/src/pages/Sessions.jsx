import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Sessions() {
  const [rows, setRows] = useState([]);
  const [devices, setDevices] = useState([]);
  const [rules, setRules] = useState(null);
  const [deviceId, setDeviceId] = useState("");
  const [err, setErr] = useState("");
  const load = () =>
    Promise.all([api("/配网闸"), api("/待入网册"), api("/配网规")])
      .then(([s, d, r]) => {
        setRows(s);
        setDevices(d);
        setRules(r);
        if (!deviceId && d[0]) setDeviceId(String(d[0].id));
      })
      .catch((e) => setErr(String(e.message || e)));
  useEffect(() => {
    load();
  }, []);
  const sideRead = (id) =>
    api(`/配网闸/${id}/窗旁读?project=1`).then(load).catch((e) => setErr(String(e.message || e)));
  return (
    <div className="panel">
      <h2>配网闸</h2>
      <div className="row">
        <select value={deviceId} onChange={(e) => setDeviceId(e.target.value)}>
          {devices.map((d) => <option key={d.id} value={d.id}>{d.id} · {d.name}</option>)}
        </select>
        <button onClick={() => api("/配网闸/开闸", { method: "POST", body: JSON.stringify({ device_id: Number(deviceId) }) }).then(load).catch((e) => setErr(String(e.message || e)))}>开闸</button>
      </div>
      {rules && (
        <p className="mono">
          配网规现读：窗{rules.window_sec}s · 在途{rules.window_policy} · 第{rules.rev}版
        </p>
      )}
      {err && <div className="err">{err}</div>}
      <table>
        <thead>
          <tr>
            <th>会话</th><th>设备</th><th>状态</th><th>快照窗</th><th>规窗</th>
            <th>有效窗</th><th>来源</th><th>到期</th><th>开闸时</th><th></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td className="mono">{r.id}</td>
              <td className="mono">{r.device_id}</td>
              <td><span className={"pill" + (r.status.includes("失败") || r.status.includes("回退") || r.status.includes("过期") ? " bad" : "")}>{r.status}</span></td>
              <td className="mono">{r.snapshot_window_sec}</td>
              <td className="mono">{r.rule_window_sec}</td>
              <td className="mono strong">{r.effective_window_sec}</td>
              <td><span className="pill">{r.window_src}</span></td>
              <td className="mono">{r.expired ? "已到期" : r.expires_at}</td>
              <td className="mono">{r.opened_at}</td>
              <td>
                <button className="ghost" onClick={() => sideRead(r.id)}>窗旁读</button>{" "}
                <button className="ghost" onClick={() => api(`/配网闸/${r.id}/关闸`, { method: "POST" }).then(load).catch((e) => setErr(String(e.message || e)))}>关闸</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
