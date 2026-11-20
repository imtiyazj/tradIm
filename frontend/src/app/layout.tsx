import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Halal Trader",
  description: "AI-powered Shariah-compliant stock research",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
