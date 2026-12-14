# TallyTrail mobile

The Android-first Expo app supports invite acceptance, device-key registration, login and an
assignment placeholder. Capture and sync are part of MOB-B.

## Run on Expo Go

1. Copy `.env.example` to `.env` and set `EXPO_PUBLIC_API_BASE_URL` to the machine's LAN address.
   The mock API uses `http://10.50.193.119:8090/api/v1`; the real API uses
   `http://10.50.193.119:8000/api/v1`.
2. Start the selected API from the repository root. For the mock API, run
   `docker compose --profile mock up mock-api`.
3. Install dependencies with `npm ci`, then run `npx expo start --lan` and scan the QR code in Expo
   Go. The phone and development machine must be on the same Wi-Fi network.

The mock server accepts any invite code and a six-digit PIN, then returns its synthetic officer
fixture. It does not persist invites or device registrations.

## Checks

```sh
npm run typecheck
npm run lint
npm test
npm run vector:emit
```

After emitting a vector, run `uv run pytest tests/vectors/test_mobile_vector.py -q` from `backend/`
to verify its signature with the backend implementation.
