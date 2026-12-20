import Link from "next/link";

export default function NotFound() {
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center px-6 text-center">
      <h1 className="text-2xl font-semibold tracking-tight">Page not found</h1>
      <p className="mt-2 text-ink-soft">This address does not match a page in the console.</p>
      <Link href="/overview" className="mt-5 rounded-md bg-cobalt px-4 py-2 font-medium text-white hover:bg-cobalt-deep">
        Go to Overview
      </Link>
    </main>
  );
}
