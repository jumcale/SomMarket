import { Link } from "react-router-dom";

export default function NotFound() {
  return (
    <div className="container-x py-24">
      <p className="label">404</p>
      <h1 className="mt-2 text-4xl font-extrabold sm:text-5xl">Page not found</h1>
      <p className="mt-4 text-muted-foreground">The page you are looking for does not exist or has moved.</p>
      <Link to="/" className="btn-primary mt-8">Back to home</Link>
    </div>
  );
}
