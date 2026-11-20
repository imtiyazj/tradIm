import type { Metadata } from "next";
import { ClerkProvider } from "@clerk/nextjs";
import "./globals.css";

export const metadata: Metadata = {
  title: "Halal Trader",
  description: "AI-powered Shariah-compliant stock research",
  // Lets the macOS desktop app find this deployment's backend (desktop/).
  other: { "tradim-api-url": process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000" },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <ClerkProvider>
      <html lang="en">
        <body>{children}</body>
      </html>
    </ClerkProvider>
  );
}
