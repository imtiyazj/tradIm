/** @type {import('next').NextConfig} */
const nextConfig = {
  // Exported as static files that the backend serves to the Mac app
  // (TRADIM_WEB_DIR). trailingSlash makes every page a folder/index.html.
  output: "export",
  trailingSlash: true,
  env: {
    NEXT_PUBLIC_API_URL: process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000",
  },
}
module.exports = nextConfig
