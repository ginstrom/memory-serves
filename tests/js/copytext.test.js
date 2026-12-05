// Run by tests/test_copytext_js.py (node --test). The copy button must work, or fail
// visibly, when navigator.clipboard.writeText is missing, throws or rejects.
const test = require("node:test");
const assert = require("node:assert/strict");
const { copyText } = require("../../src/memoryserves/static/copytext.js");

function fakeInput(value) {
  return { value, selected: 0, select() { this.selected += 1; } };
}
function fakeDocument(result) {
  return { commands: [], execCommand(name) {
    this.commands.push(name);
    if (result instanceof Error) throw result;
    return result;
  } };
}

test("uses the async clipboard when it works", async () => {
  const written = [];
  const clipboard = { writeText: async (text) => { written.push(text); } };
  const doc = fakeDocument(true);
  assert.equal(await copyText(fakeInput("http://h:8765/api/v1/memories/1"), clipboard, doc), true);
  assert.deepEqual(written, ["http://h:8765/api/v1/memories/1"]);
  assert.deepEqual(doc.commands, []);
});

test("falls back to execCommand when writeText rejects (permission denied, no focus)", async () => {
  const clipboard = { writeText: () => Promise.reject(new Error("NotAllowedError")) };
  const doc = fakeDocument(true);
  const input = fakeInput("x");
  assert.equal(await copyText(input, clipboard, doc), true);
  assert.deepEqual(doc.commands, ["copy"]);
  assert.ok(input.selected >= 1);
});

test("falls back to execCommand when writeText throws synchronously", async () => {
  const clipboard = { writeText: () => { throw new Error("boom"); } };
  const doc = fakeDocument(true);
  assert.equal(await copyText(fakeInput("x"), clipboard, doc), true);
  assert.deepEqual(doc.commands, ["copy"]);
});

test("falls back to execCommand when there is no clipboard (insecure context)", async () => {
  const doc = fakeDocument(true);
  assert.equal(await copyText(fakeInput("x"), null, doc), true);
  assert.deepEqual(doc.commands, ["copy"]);
});

test("reports failure when the fallback is refused or throws", async () => {
  const rejecting = { writeText: () => Promise.reject(new Error("no")) };
  assert.equal(await copyText(fakeInput("x"), rejecting, fakeDocument(false)), false);
  assert.equal(await copyText(fakeInput("x"), null, fakeDocument(new Error("blocked"))), false);
});
