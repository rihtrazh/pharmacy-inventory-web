import type { Metadata } from "next";
import { Providers } from "@/features/auth/provider";
import "@fontsource-variable/inter";
import "@/styles/globals.css";
export const metadata: Metadata = {
  title: "Аптечный склад",
  description: "Оперативный складской учёт аптечного пункта",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ru">
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
