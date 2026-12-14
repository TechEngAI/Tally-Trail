import { apiRequest } from "../client";
import * as SecureStore from "expo-secure-store";

jest.mock("expo-secure-store", () => ({
  getItemAsync: jest.fn(),
  setItemAsync: jest.fn(),
  deleteItemAsync: jest.fn(),
  WHEN_UNLOCKED_THIS_DEVICE_ONLY: "WHEN_UNLOCKED_THIS_DEVICE_ONLY",
}));

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as Response;
}

describe("API client", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    jest.mocked(SecureStore.getItemAsync).mockResolvedValue(
      JSON.stringify({
        accessToken: "old-access",
        refreshToken: "refresh-token",
      }),
    );
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  test("refreshes once and retries an AUTH_REQUIRED request", async () => {
    const fetchMock = jest
      .spyOn(global, "fetch")
      .mockResolvedValueOnce(
        jsonResponse(
          {
            error: {
              code: "AUTH_REQUIRED",
              message: "Expired",
              request_id: "r1",
            },
          },
          401,
        ),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          access_token: "new-access",
          token_type: "Bearer",
          expires_in: 900,
          refresh_token: "new-refresh",
          refresh_expires_in: 604800,
          user: {},
        }),
      )
      .mockResolvedValueOnce(jsonResponse({ id: "user-1" }));

    await expect(apiRequest<{ id: string }>("/me")).resolves.toEqual({
      id: "user-1",
    });

    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[0]?.[1]?.headers).toBeInstanceOf(Headers);
    expect(
      (fetchMock.mock.calls[0]?.[1]?.headers as Headers).get("Authorization"),
    ).toBe("Bearer old-access");
    expect(fetchMock.mock.calls[1]?.[0]).toContain("/auth/refresh");
    expect(
      (fetchMock.mock.calls[2]?.[1]?.headers as Headers).get("Authorization"),
    ).toBe("Bearer new-access");
    expect(SecureStore.setItemAsync).toHaveBeenCalledWith(
      "tt.auth.session",
      JSON.stringify({
        accessToken: "new-access",
        refreshToken: "new-refresh",
      }),
      expect.any(Object),
    );
  });
});
