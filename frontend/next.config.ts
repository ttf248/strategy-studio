import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  experimental: {
    optimizePackageImports: ["antd", "@ant-design/icons"],
  },
  allowedDevOrigins: ["127.0.0.1", "localhost", "101.133.139.130"],
};

export default nextConfig;
