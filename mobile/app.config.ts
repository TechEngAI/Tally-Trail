import type { ExpoConfig } from "expo/config";

const config: ExpoConfig = {
  name: "TallyTrail",
  slug: "tallytrail",
  scheme: "tallytrail",
  plugins: ["expo-router"],
  experiments: { typedRoutes: true },
  extra: {
    apiBaseUrl:
      process.env.EXPO_PUBLIC_API_BASE_URL ?? "http://10.0.2.2:8090/api/v1",
  },
};

export default config;
