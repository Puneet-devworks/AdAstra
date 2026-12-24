import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "AdAstra – Marketing Intelligence & Optimization",
  description: "AI Marketing Intelligence & Campaign Optimization Platform by Solutioneers",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="antialiased min-h-screen">{children}</body>
    </html>
  );
}
