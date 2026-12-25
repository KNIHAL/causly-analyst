import type { Metadata } from "next";
import type { ReactNode } from "react";
import localFont from "next/font/local";
import "./globals.css";
import RuntimeBoot from "@/components/RuntimeBoot";
import UpdateBanner from "@/components/UpdateBanner";
import { Sidebar } from "@/components/sidebar/Sidebar";

// Fonts ship with the app (via @fontsource packages) so builds and the app itself never need the network.
const geistSans = localFont({
  src: "../../node_modules/@fontsource-variable/geist/files/geist-latin-wght-normal.woff2",
  variable: "--font-geist-sans",
  weight: "100 900",
});

const geistMono = localFont({
  src: "../../node_modules/@fontsource-variable/geist-mono/files/geist-mono-latin-wght-normal.woff2",
  variable: "--font-geist-mono",
  weight: "100 900",
});

const display = localFont({
  src: "../../node_modules/@fontsource/instrument-serif/files/instrument-serif-latin-400-normal.woff2",
  variable: "--font-instrument",
  weight: "400",
});

export const metadata: Metadata = {
  title: "Causly Analyst",
  description: "Local-first AI data analyst",
};

// Sets the theme before first paint so there is no light/dark flash.
const themeScript = `try{document.documentElement.dataset.theme=localStorage.getItem("causly-theme")||"light"}catch(e){}`;

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html
      lang="en"
      suppressHydrationWarning
      className={`${geistSans.variable} ${geistMono.variable} ${display.variable} h-full antialiased`}
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="flex h-full overflow-hidden">
        <RuntimeBoot>
          <Sidebar />

          <main className="min-w-0 flex-1 overflow-hidden">{children}</main>
          <UpdateBanner />
        </RuntimeBoot>
      </body>
    </html>
  );
}
