/** @type {import('next').NextConfig} */
const nextConfig = {
  // Static export for Netlify; standalone server for the Docker image
  output: process.env.NEXT_OUTPUT === "export" ? "export" : "standalone",
  trailingSlash: process.env.NEXT_OUTPUT === "export",
};
export default nextConfig;
