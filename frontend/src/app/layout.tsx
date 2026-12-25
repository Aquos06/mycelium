import type { Metadata, Viewport } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";
import { ThemeSync } from "@/components/ui/ThemeSync";
import { QueryProvider } from "@/lib/query-provider";
import { DEFAULT_THEME, THEME_COLOR, THEME_SCRIPT } from "@/lib/theme";

const geist = Geist({ variable: "--font-geist", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "mycelium",
  description: "Your assistant, on its bus: chat, the live timeline, modules, settings.",
  applicationName: "mycelium",
  manifest: "/manifest.webmanifest",
  icons: { icon: "/icon.svg" },
  appleWebApp: { capable: true, title: "mycelium", statusBarStyle: "default" },
};

export const viewport: Viewport = {
  viewportFit: "cover",
  themeColor: THEME_COLOR[DEFAULT_THEME === "light" ? "light" : "dark"],
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    // data-theme is the server's guess; the inline script corrects it to the stored choice before the first paint
    // (so the attribute may differ at hydration, which is the point).
    <html lang="en" data-theme="dark" suppressHydrationWarning className={`${geist.variable} ${geistMono.variable} h-full antialiased`}>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body className="min-h-full bg-surface text-ink">
        <ThemeSync />
        <QueryProvider>{children}</QueryProvider>
      </body>
    </html>
  );
}
