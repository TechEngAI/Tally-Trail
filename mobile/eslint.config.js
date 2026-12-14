const commonJsConfig = {
  languageOptions: {
    ecmaVersion: "latest",
    sourceType: "commonjs",
    globals: {
      module: "readonly",
      require: "readonly",
    },
  },
  rules: {
    "no-undef": "error",
    "no-unused-vars": "error",
  },
};

module.exports = [
  {
    files: ["**/*.js"],
    ignores: ["node_modules/**", "scaffold/**"],
    ...commonJsConfig,
  },
];
