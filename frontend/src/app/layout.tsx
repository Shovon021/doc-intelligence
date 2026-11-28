import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "CareGuide Document Intelligence",
  description: "AI-Powered Financial Document Processing, Grounded Extraction, Validation & Cross-Verification",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
