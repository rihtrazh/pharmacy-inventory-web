import Link from "next/link";
export default function NotFound() {
  return (
    <main>
      <h1>Страница не найдена</h1>
      <Link href="/stock">К остаткам</Link>
    </main>
  );
}
