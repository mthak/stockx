import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "StockX · Options Intelligence",
  description: "Deterministic stock and options decision-support dashboard.",
  icons: { icon: "/favicon.svg", shortcut: "/favicon.svg" },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
