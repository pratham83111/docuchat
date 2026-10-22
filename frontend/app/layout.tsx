import type { Metadata } from "next";
import Link from "next/link";
import { Schibsted_Grotesk, Source_Serif_4 } from "next/font/google";
import AccountMenu from "@/components/AccountMenu";
import AuthGate from "@/components/AuthGate";
import "./globals.css";

const ui = Schibsted_Grotesk({ variable: "--font-schibsted", subsets: ["latin"] });
const read = Source_Serif_4({ variable: "--font-source-serif", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "DocuChat",
  description: "Ask questions about your PDFs. Every answer points to the page it came from.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${ui.variable} ${read.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col">
        <header className="mx-auto flex w-full max-w-6xl items-baseline justify-between px-5 pt-5">
          <Link href="/" className="text-lg font-semibold tracking-tight">
            DocuChat
          </Link>
          <div className="flex flex-wrap items-baseline justify-end gap-x-5 gap-y-2">
            <nav className="flex gap-5 text-sm text-ink-soft">
              <Link href="/" className="hover:text-ink">
                Chat
              </Link>
              <Link href="/eval" className="hover:text-ink">
                How well it works
              </Link>
            </nav>
            <AccountMenu />
          </div>
        </header>
        <AuthGate>{children}</AuthGate>
      </body>
    </html>
  );
}
