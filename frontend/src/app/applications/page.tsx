"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useAuth } from "@/components/auth/auth-provider";
import { apiRequest, ApiError } from "@/lib/api";

type Stage = "draft" | "applied" | "interview" | "closed";
type Application = {
  id: string; job_title: string; company: string; stage: Stage;
  history: { source: Stage; destination: Stage; at: string }[];
};
const next: Record<Stage, Stage[]> = {
  draft: ["applied", "closed"], applied: ["interview", "closed"],
  interview: ["closed"], closed: [],
};
const labels: Record<Stage, string> = {
  draft: "Rascunho", applied: "Candidatura registrada", interview: "Entrevista", closed: "Encerrada",
};

export default function ApplicationsPage() {
  const { user, loading, refreshSession } = useAuth();
  const [items, setItems] = useState<Application[]>([]);
  const [selected, setSelected] = useState<Application | null>(null);
  const [title, setTitle] = useState("");
  const [company, setCompany] = useState("");
  const [busy, setBusy] = useState(false);
  const [fetching, setFetching] = useState(true);
  const [loadedUserId, setLoadedUserId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const userId = user?.id;
  function fail(err: unknown) {
    if (err instanceof ApiError && err.status === 401) {
      setError("Sessão inválida. Entre novamente.");
      void refreshSession();
    } else setError("Não foi possível concluir a operação. Tente novamente.");
  }
  useEffect(() => {
    let active = true;
    if (!userId) return () => { active = false; };
    apiRequest<Application[]>("/api/v1/applications")
      .then((data) => {
        if (active) {
          setItems(data);
          setSelected(null);
          setError("");
          setLoadedUserId(userId);
        }
      })
      .catch((err: unknown) => {
        if (active) {
          if (err instanceof ApiError && err.status === 401) void refreshSession();
          setItems([]);
          setSelected(null);
          setError("Não foi possível carregar as candidaturas.");
          setLoadedUserId(userId);
        }
      })
      .finally(() => { if (active) setFetching(false); });
    return () => { active = false; };
  }, [userId, refreshSession]);
  async function create(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const item = await apiRequest<Application>("/api/v1/applications", { method: "POST", body: JSON.stringify({ job_title: title, company }) });
      setItems((old) => [item, ...old]); setSelected(item); setTitle(""); setCompany("");
    } catch (err) { fail(err); } finally { setBusy(false); }
  }
  async function open(id: string) {
    setBusy(true); setError("");
    try { setSelected(await apiRequest<Application>(`/api/v1/applications/${id}`)); }
    catch (err) { fail(err); } finally { setBusy(false); }
  }
  async function change(stage: Stage) {
    if (!selected) return;
    setBusy(true); setError("");
    try {
      const item = await apiRequest<Application>(`/api/v1/applications/${selected.id}/stage`, { method: "PATCH", body: JSON.stringify({ stage }) });
      setSelected(item); setItems((old) => old.map((i) => i.id === item.id ? item : i));
    } catch (err) { fail(err); } finally { setBusy(false); }
  }
  if (loading || !user) return <main className="p-6">Verificando sessão...</main>;
  return <main className="mx-auto max-w-3xl space-y-6 p-6">
    <Link href="/" className="underline">Voltar</Link>
    <h1 className="text-2xl font-semibold">Candidaturas</h1>
    <form onSubmit={(event) => void create(event)} className="flex flex-wrap gap-3">
      <label>Vaga <input className="w-full rounded border p-2" required maxLength={120} value={title} onChange={(e) => setTitle(e.target.value)} /></label>
      <label>Empresa <input className="w-full rounded border p-2" required maxLength={120} value={company} onChange={(e) => setCompany(e.target.value)} /></label>
      <button className="rounded border px-4" disabled={busy}>Criar candidatura</button>
    </form>
    {error && <p role="alert" className="text-destructive">{error}</p>}
    {fetching || loadedUserId !== user.id ? <p>Carregando...</p> : items.length === 0 ? error ? null : <p>Nenhuma candidatura cadastrada.</p> : <ul className="space-y-2">{items.map((item) => <li key={item.id}><button className="w-full rounded border p-3 text-left" disabled={busy} onClick={() => void open(item.id)}>{item.job_title} · {item.company} — {labels[item.stage]}</button></li>)}</ul>}
    {selected && loadedUserId === user.id && <section className="space-y-3 rounded border p-4"><h2 className="text-lg font-semibold">{selected.job_title} · {selected.company}</h2><p>Etapa: {labels[selected.stage]}</p><div className="flex flex-wrap gap-2">{next[selected.stage].map((stage) => <button className="rounded border p-2" disabled={busy} key={stage} onClick={() => void change(stage)}>Mover para {labels[stage]}</button>)}</div><h3 className="font-medium">Histórico</h3>{selected.history.length === 0 ? <p>Nenhuma mudança registrada.</p> : <ol>{selected.history.map((entry, index) => <li key={index}>{labels[entry.source]} → {labels[entry.destination]} · {new Date(entry.at).toLocaleString("pt-BR")}</li>)}</ol>}</section>}
  </main>;
}
