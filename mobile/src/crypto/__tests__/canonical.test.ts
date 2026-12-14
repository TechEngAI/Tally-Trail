import { canonicalJson } from "../canonical";

function decode(value: unknown): string {
  return new TextDecoder().decode(canonicalJson(value));
}

describe("canonical JSON", () => {
  test("sorts keys recursively without whitespace", () => {
    expect(decode({ z: 1, a: { d: 2, b: 3 } })).toBe(
      '{"a":{"b":3,"d":2},"z":1}',
    );
  });

  test("sorts keys by Unicode code point and keeps Unicode unescaped", () => {
    expect(decode({ "\u{10000}": "Àdùnní ✓", "\uE000": null })).toBe(
      '{"\uE000":null,"\u{10000}":"Àdùnní ✓"}',
    );
  });

  test.each([1.5, Number.NaN, Number.POSITIVE_INFINITY])(
    "rejects a non-integer number (%s)",
    (value) => {
      expect(() => canonicalJson({ nested: [value] })).toThrow(
        "Canonical JSON only supports integers.",
      );
    },
  );
});
