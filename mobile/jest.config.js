/** @type {import('jest').Config} */
const expoPreset = require("jest-expo/jest-preset");

module.exports = {
  preset: "jest-expo",
  transformIgnorePatterns: expoPreset.transformIgnorePatterns.map((pattern) =>
    pattern.replace(
      "|standard-navigation",
      "|standard-navigation|@noble/curves|@noble/hashes",
    ),
  ),
  testMatch: ["**/__tests__/**/*.test.ts", "**/__tests__/**/*.test.tsx"],
  setupFiles: ["react-native-get-random-values"],
  clearMocks: true,
};
