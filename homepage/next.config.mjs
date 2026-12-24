/** @type {import('next').NextConfig} */
// The Content-Security-Policy is generated per request (nonce-based, strict
// `script-src`) in `src/proxy.ts` — a static header here would clash with it.
const nextConfig = {
  reactStrictMode: true,
  // Keep the dev overlay out of screenshots and mobile navigation.
  devIndicators: false,
  // F-14: do not advertise the framework in every response.
  poweredByHeader: false,
  // Keep the dev server and the production build out of each other's files.
  //
  // Both modes used to write chunk files into `.next/`, so running `next dev`
  // (or a second `next build`) while `next start` was serving the site replaced
  // the hashed CSS chunks underneath the running server. The HTML still pointed
  // at the old names, the requests 404'd, and every page rendered with no
  // styles at all until the server happened to be restarted. A separate dist dir
  // per mode makes that impossible.
  distDir:
    process.env.SPT_DIST_DIR ??
    (process.env.NODE_ENV === "development" ? ".next-dev" : ".next"),
  experimental: {
    agentUpgrade: "security",
    optimizePackageImports: ["lucide-react", "framer-motion"],
  },
  // The desk API runs as a separate FastAPI process. Proxying it through Next
  // keeps the browser same-origin, so the HttpOnly session cookie is first-party
  // and there is no CORS preflight in the hot path.
  async rewrites() {
    const api = process.env.SPT_API_URL ?? "http://127.0.0.1:8000";
    return [
      { source: "/api/desk/:path*", destination: `${api}/api/v1/:path*` },
    ];
  },

  // The desk used to live at the root (/terminal, /signals, ...). Every app
  // screen now sits under /dashboard/*; old bookmarks and shared links are
  // redirected instead of breaking.
  async redirects() {
    const moved = [
      "terminal",
      "chart",
      "signals",
      "chart-analyzer",
      "news-signals",
      "news",
      "alerts",
      "backtest",
      "subscription",
      "profile",
      "settings",
      "admin",
      "workspace",
    ];
    return moved.map((section) => ({
      source: `/${section}`,
      destination: `/dashboard/${section}`,
      permanent: false,
    }));
  },

  // Baseline response hardening (F-14: CSP added; nonce-based script-src is the
  // follow-up once the inline boot scripts move behind middleware).
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Cross-Origin-Resource-Policy", value: "same-origin" },
          { key: "X-Permitted-Cross-Domain-Policies", value: "none" },
          { key: "X-Frame-Options", value: "SAMEORIGIN" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          {
            key: "Permissions-Policy",
            value: "camera=(), microphone=(), geolocation=(), payment=()",
          },
          { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
          { key: "Strict-Transport-Security", value: "max-age=31536000" },
        ],
      },
    ];
  },
};

export default nextConfig;
