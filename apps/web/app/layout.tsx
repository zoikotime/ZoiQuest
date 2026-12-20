import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "ZoiQuest", template: "%s | ZoiQuest" },
  description: "Global Discovery Intelligence console",
  robots: { index: false, follow: false },
  // No approved logo or favicon has been supplied, so none is invented.
  icons: { icon: "data:," },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en-US" dir="ltr">
      <body>{children}</body>
    </html>
  );
}
