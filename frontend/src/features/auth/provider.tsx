"use client";
import {
  createContext,
  useContext,
  useState,
  useEffect,
  type ReactNode,
} from "react";
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { usePathname, useRouter } from "next/navigation";
import Link from "next/link";
import {
  Boxes,
  Files,
  ReceiptText,
  BookOpen,
  Settings2,
  ChartNoAxesCombined,
  CalendarClock,
  ScanBarcode,
  Menu,
  X,
  LogOut,
  type LucideIcon,
} from "lucide-react";
import { z } from "zod";
import { api, ApiError } from "@/shared/api/client";
import { profileSchema, type Profile } from "@/shared/api/schemas";
import { Brand, ErrorNotice } from "@/shared/ui/common";
import styles from "@/shared/ui/workspace.module.css";
const Context = createContext<Profile | null>(null);
export function useProfile() {
  const profile = useContext(Context);
  if (!profile) throw new Error("Профиль не загружен");
  return profile;
}
export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { retry: false, staleTime: 15000 },
          mutations: { retry: false },
        },
      }),
  );
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
export function Guard({
  children,
  permission = "view_warehouse",
}: {
  children: ReactNode;
  permission?: string;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const cache = useQueryClient();
  const [open, setOpen] = useState(false);
  const [logoutError, setLogoutError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const query = useQuery({
    queryKey: ["profile"],
    queryFn: async ({ signal }) => {
      const profile = await api("/auth/me", profileSchema, { signal });
      const previous = cache.getQueryData<Profile>(["profile"]);
      if (previous && previous.id !== profile.id) {
        const otherQueries = {
          predicate: (q: { queryKey: readonly unknown[] }) =>
            q.queryKey[0] !== "profile",
        };
        await cache.cancelQueries(otherQueries);
        cache.removeQueries(otherQueries);
      }
      return profile;
    },
    retry: false,
    refetchOnWindowFocus: true,
  });
  useEffect(() => {
    const handler = (event: Event) => {
      if (event instanceof CustomEvent && event.detail === 401) {
        void cache.cancelQueries();
        cache.clear();
        router.replace("/login?next=" + encodeURIComponent(pathname));
      } else {
        void cache.invalidateQueries({ queryKey: ["profile"] });
      }
    };
    window.addEventListener("api-auth-error", handler);
    return () => window.removeEventListener("api-auth-error", handler);
  }, [cache, pathname, router]);
  useEffect(() => {
    if (query.error instanceof ApiError && query.error.status === 401) {
      cache.clear();
      router.replace("/login?next=" + encodeURIComponent(pathname));
    }
  }, [query.error, cache, pathname, router]);
  if (query.isPending) return <p role="status">Проверяем сеанс…</p>;
  if (query.error)
    return (
      <ErrorNotice error={query.error} retry={() => void query.refetch()} />
    );
  const profile = query.data;
  async function logout() {
    if (busy) return;
    setBusy(true);
    try {
      await api("/auth/logout", z.undefined(), { method: "POST" });
      await cache.cancelQueries();
      cache.clear();
      router.replace("/login");
    } catch (error) {
      setLogoutError(error);
      setBusy(false);
    }
  }
  const sections: [string, string, LucideIcon][] = [
    ["/stock", "Остатки", Boxes],
    ["/documents", "Документы", Files],
    ["/cash-events", "Кассовые события", ReceiptText],
    ["/catalog/products", "Справочники", BookOpen],
  ];
  if (
    profile.permissions.includes("manage_users") ||
    profile.permissions.includes("manage_settings")
  )
    sections.push([
      profile.permissions.includes("manage_users")
        ? "/admin/users"
        : "/admin/settings",
      "Управление",
      Settings2,
    ]);
  const reports: typeof sections = [
    ["/stock/replenishment", "Пополнение и заявка", ChartNoAxesCombined],
    ["/stock/expiring", "Сроки годности", CalendarClock],
    ["/stock/history", "История по SGTIN", ScanBarcode],
  ];
  const activeSection =
    pathname === "/stock/expiry-checks"
      ? "/stock/expiring"
      : pathname.startsWith("/stock/") &&
          !reports.some(([href]) => href === pathname)
        ? "/stock"
        : pathname;
  function navItem([href, label, Icon]: (typeof sections)[number]) {
    const active = href.startsWith("/stock")
      ? activeSection === href
      : activeSection.split("/")[1] === href.split("/")[1];
    return (
      <Link
        key={href}
        href={href}
        aria-current={active ? "page" : undefined}
        onClick={() => setOpen(false)}
      >
        <Icon aria-hidden="true" />
        {label}
      </Link>
    );
  }
  const sublinks = pathname.startsWith("/catalog/")
    ? [
        ["/catalog/products", "Товары"],
        ["/catalog/suppliers", "Поставщики"],
      ]
    : pathname.startsWith("/admin/")
      ? [
          ...(profile.permissions.includes("manage_users")
            ? [["/admin/users", "Сотрудники"]]
            : []),
          ...(profile.permissions.includes("manage_settings")
            ? [["/admin/settings", "Настройки"]]
            : []),
        ]
      : [];
  return (
    <Context.Provider value={profile}>
      <div className={styles.shell} key={profile.id}>
        <aside
          className={styles.sidebar}
          data-open={open}
          onKeyDown={(e) => {
            if (e.key === "Escape" && open) {
              setOpen(false);
              e.currentTarget.querySelector("button")?.focus();
            }
          }}
        >
          <button
            type="button"
            className={styles.menu}
            onClick={() => setOpen(!open)}
            aria-controls="sections"
            aria-label="Меню"
            aria-expanded={open}
          >
            {open ? <X /> : <Menu />}
          </button>
          <div className={styles.brand}>
            <Brand />
            <strong>Аптечный склад</strong>
          </div>
          <nav id="sections" aria-label="Основные разделы">
            {sections.map(navItem)}
            <small>Контроль запасов</small>
            {reports.map(navItem)}
          </nav>
          <footer className={styles.account}>
            <span className={styles.avatar} aria-hidden="true">
              {profile.name[0]}
            </span>
            <div>
              {profile.name}
              <small>
                {profile.role === "manager" ? "Руководитель" : "Фармацевт"}
              </small>
            </div>
            <button
              type="button"
              data-leaves-workspace
              disabled={busy}
              onClick={() => void logout()}
              aria-label="Выйти"
              title="Выйти"
            >
              <LogOut />
            </button>
          </footer>
          {logoutError !== null && <ErrorNotice error={logoutError} />}
        </aside>
        <main className={styles.main}>
          {sublinks.length > 0 && (
            <nav aria-label="Подразделы" className={styles.tabs}>
              {sublinks.map(([href, label]) => (
                <Link
                  key={href}
                  href={href}
                  aria-current={pathname === href ? "page" : undefined}
                >
                  {label}
                </Link>
              ))}
            </nav>
          )}
          {profile.permissions.some((p) => p === permission) ? (
            children
          ) : (
            <>
              <h1>Доступ ограничен</h1>
              <p>Для этого раздела нужны другие полномочия.</p>
              <Link href="/stock">К остаткам</Link>
            </>
          )}
        </main>
      </div>
    </Context.Provider>
  );
}
