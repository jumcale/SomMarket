import { Link } from "react-router-dom";

export function Loading({ label = "Loading" }) {
  return (
    <div role="status" className="container-x py-24 text-sm text-muted-foreground">
      <span className="inline-block h-4 w-4 animate-spin border-2 border-brand border-t-transparent align-middle" />
      <span className="ml-3 align-middle">{label}…</span>
    </div>
  );
}

export function ErrorState({ error, title = "Something went wrong" }) {
  return (
    <div role="alert" className="container-x py-24">
      <h1 className="text-3xl font-bold">{title}</h1>
      <p className="mt-3 text-muted-foreground">{error?.message || "Please try again."}</p>
      <Link to="/" className="btn-outline mt-6">Back to home</Link>
    </div>
  );
}
