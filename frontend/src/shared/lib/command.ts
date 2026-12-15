"use client";
import { useRef, useState, useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
export function useCommand() {
  const lock = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const cache = useQueryClient();
  async function run(action: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError(null);
    try {
      await action();
      await cache.invalidateQueries();
    } catch (e) {
      setError(e);
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  return { busy, error, setError, run };
}
export function useUnsaved(dirty: boolean) {
  useEffect(() => {
    if (!dirty) return;
    // A same-URL entry lets Back ask before Next.js unmounts the dirty form.
    const url = location.href;
    const token = crypto.randomUUID();
    let leaving = false;
    history.pushState({ ...history.state, unsavedGuard: token }, "", url);
    const unload = (e: BeforeUnloadEvent) => {
      if (!leaving) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    const confirmLeave = () =>
      confirm("Уйти и потерять несохранённые изменения?");
    const click = (e: MouseEvent) => {
      if (
        !(e.target instanceof Element) ||
        e.button !== 0 ||
        e.ctrlKey ||
        e.metaKey ||
        e.shiftKey ||
        e.altKey
      )
        return;
      const target = e.target.closest("a[href], [data-leaves-workspace]");
      if (!target || target.getAttribute("target") === "_blank") return;
      if (!confirmLeave()) {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    const pop = (e: PopStateEvent) => {
      if (leaving) return;
      e.stopImmediatePropagation();
      if (e.state?.unsavedGuard === token) return; // Back was cancelled; Forward restored the guard.
      if (confirmLeave()) {
        leaving = true;
        history.back();
      } else history.forward();
    };
    window.addEventListener("beforeunload", unload);
    window.addEventListener("popstate", pop, true);
    document.addEventListener("click", click, true);
    return () => {
      window.removeEventListener("beforeunload", unload);
      window.removeEventListener("popstate", pop, true);
      document.removeEventListener("click", click, true);
      // Saving removes the temporary entry, without leaving the document.
      if (
        !leaving &&
        location.href === url &&
        history.state?.unsavedGuard === token
      )
        history.back();
    };
  }, [dirty]);
}
