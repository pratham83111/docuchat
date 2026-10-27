import { useCallback, useEffect, useRef, useState } from "react";
import { Doc, deleteDoc, listDocs, uploadDoc } from "@/lib/api";
import { isReady, mergeDocs, needsPolling, nextSelection, withoutDoc } from "@/lib/docs";

type Report = (message: string | null) => void;

export function useDocuments(report: Report) {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [docsLoading, setDocsLoading] = useState(true);
  const [selected, setSelected] = useState<string[]>([]);
  const [uploading, setUploading] = useState(false);

  // Ids seen while not ready, for auto-select (see nextSelection).
  const awaitingRef = useRef(new Set<string>());
  // Uploaded docs a stale list may not include yet, and the latest list request that counts.
  const heldRef = useRef(new Set<string>());
  const seqRef = useRef(0);
  const inFlightRef = useRef(false);
  const docsRef = useRef<Doc[]>([]);
  const selectedRef = useRef<string[]>([]);

  const applyList = useCallback((list: Doc[]) => {
    const merged = mergeDocs(docsRef.current, list, heldRef.current);
    // only lists requested after an upload reach here, so a doc still missing is really gone
    heldRef.current.clear();
    const r = nextSelection(selectedRef.current, merged, awaitingRef.current);
    awaitingRef.current = r.awaiting;
    docsRef.current = merged;
    setDocs(merged);
    setSelected(r.selected);
  }, []);

  const polling = needsPolling(docs);

  useEffect(() => {
    selectedRef.current = selected;
  }, [selected]);

  useEffect(() => {
    let cancelled = false;
    const seq = ++seqRef.current;
    listDocs()
      .then((list) => {
        if (cancelled || seq !== seqRef.current) return;
        applyList(list);
        const first = list.filter(isReady).slice(0, 1).map((d) => d.id);
        selectedRef.current = first;
        setSelected(first);
      })
      .catch((e) => {
        if (!cancelled) report(e instanceof Error ? e.message : "Could not reach the server");
      })
      .finally(() => {
        if (!cancelled) setDocsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [applyList, report]);

  useEffect(() => {
    if (!polling) return;
    let cancelled = false;
    const timer = setInterval(async () => {
      if (inFlightRef.current) return;
      inFlightRef.current = true;
      // an upload bumps seqRef, which makes a request started before it stale
      const seq = seqRef.current;
      try {
        const list = await listDocs();
        if (!cancelled && seq === seqRef.current) applyList(list);
      } catch {
        // keep the last known list and try again on the next tick
      } finally {
        if (!cancelled) inFlightRef.current = false;
      }
    }, 3000);
    return () => {
      cancelled = true;
      inFlightRef.current = false;
      clearInterval(timer);
    };
  }, [polling, applyList]);


  async function onUpload(file: File | undefined) {
    if (!file) return;
    report(null);
    setUploading(true);
    try {
      const doc = await uploadDoc(file);
      // requests started before this point may predate the upload, so ignore them
      seqRef.current++;
      awaitingRef.current.add(doc.id);
      heldRef.current.add(doc.id);
      const next = [
        ...docsRef.current.filter((d) => d.id !== doc.id),
        { id: doc.id, name: doc.name, is_sample: false, status: doc.status, error: null },
      ];
      docsRef.current = next;
      setDocs(next);
    } catch (e) {
      report(e instanceof Error ? e.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  }

  async function remove(id: string) {
    report(null);
    try {
      await deleteDoc(id);
      // requests started before this point may still list the doc, so ignore them
      seqRef.current++;
      awaitingRef.current.delete(id);
      heldRef.current.delete(id);
      const next = withoutDoc(docsRef.current, id);
      docsRef.current = next;
      setDocs(next);
      const sel = selectedRef.current.filter((x) => x !== id);
      selectedRef.current = sel;
      setSelected(sel);
    } catch (e) {
      report(e instanceof Error ? e.message : "Could not remove the document");
    }
  }

  const chatIds = selected.filter((id) => docs.some((d) => d.id === id && isReady(d)));

  const toggle = (id: string) =>
    setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));

  function select(ids: string[]) {
    selectedRef.current = ids;
    setSelected(ids);
  }

  return { docs, loading: docsLoading, selected, chatIds, uploading, toggle, select, upload: onUpload, remove };
}
