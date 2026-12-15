"use client";
import { useState, useRef, useEffect } from "react";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/shared/api/client";
import { profileSchema } from "@/shared/api/schemas";
import { safeReturn } from "@/shared/lib/format";
import { Brand, ErrorNotice, Field } from "@/shared/ui/common";
import styles from "@/shared/ui/workspace.module.css";
export function Login() {
  const router = useRouter();
  const cache = useQueryClient();
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const [checking, setChecking] = useState(true);
  useEffect(() => {
    const controller = new AbortController();
    api("/auth/me", profileSchema, { signal: controller.signal })
      .then(async (profile) => {
        if (controller.signal.aborted) return;
        await cache.cancelQueries();
        cache.clear();
        cache.setQueryData(["profile"], profile);
        router.replace(
          safeReturn(new URLSearchParams(location.search).get("next")),
        );
      })
      .catch((e) => {
        if (controller.signal.aborted) return;
        if (!(e instanceof ApiError && e.status === 401)) setError(e);
        setChecking(false);
      });
    return () => controller.abort();
  }, [router, cache]);
  if (checking) return <p role="status">Проверяем сеанс…</p>;
  return (
    <main className={styles.login}>
      <form
        className={styles.form}
        onSubmit={async (e) => {
          e.preventDefault();
          if (lock.current) return;
          lock.current = true;
          setBusy(true);
          setError(null);
          const data = new FormData(e.currentTarget);
          try {
            const profile = await api("/auth/login", profileSchema, {
              method: "POST",
              body: JSON.stringify({
                login: data.get("login"),
                password: data.get("password"),
              }),
            });
            await cache.cancelQueries();
            cache.clear();
            cache.setQueryData(["profile"], profile);
            router.replace(
              safeReturn(new URLSearchParams(location.search).get("next")),
            );
          } catch (err) {
            setError(err);
          } finally {
            lock.current = false;
            setBusy(false);
          }
        }}
      >
        <header>
          <Brand />
          <h1>Аптечный склад</h1>
          <p>Вход сотрудника</p>
        </header>
        <Field label="Логин">
          <input
            name="login"
            autoComplete="username"
            required
            maxLength={100}
          />
        </Field>
        <Field label="Пароль">
          <input
            name="password"
            type="password"
            autoComplete="current-password"
            required
            maxLength={256}
          />
        </Field>
        {error !== null && <ErrorNotice error={error} />}
        <button type="submit" disabled={busy}>
          {busy ? "Входим…" : "Войти"}
        </button>
      </form>
    </main>
  );
}
