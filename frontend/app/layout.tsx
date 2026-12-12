import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "PDF Table Cleaner",
  description: "Remove the second detected table from a PDF and export clean A4 PDF and Excel files.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}