"use client";
export default function ErrorPage({ reset }: { reset: () => void }) {
  return (
    <main>
      <h1>Не удалось открыть страницу</h1>
      <p>Повторите загрузку. Перед повтором записи проверьте её результат.</p>
      <button onClick={reset}>Повторить</button>
    </main>
  );
}
