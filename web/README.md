# TallyTrail Admin Console

The organisation and platform admin UI for TallyTrail.

## Run

```sh
npm install
npm run dev
```

The console expects the API at `http://localhost:8090/api/v1` by default. Set `VITE_API_BASE_URL` to use another API.
The public site uses `VITE_PUBLIC_API_BASE_URL`, defaulting to `http://localhost:8090/api/v1`.

## Demo logins

The mock API provides:

- `platform@demo` / any password
- `admin@demo` / any password
- `officer@demo` / any password
