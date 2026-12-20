// Run before a hosted build (see amplify.yml at the repository root).
//
// Vite writes VITE_API_URL into the page when it builds. A hosted page built without it,
// or with an address on the build machine, could not reach the API, so the build stops
// here with a message that says what to set.
//
//   VITE_API_URL=https://abc123.execute-api.ap-south-1.amazonaws.com node scripts/check-api-url.mjs
//
// A local `npm run build` does not run this check: that build shows a notice instead.

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '0.0.0.0', '[::1]']);

function problemWith(value) {
  if (!value) return 'VITE_API_URL is not set.';
  let url;
  try {
    url = new URL(value);
  } catch {
    return `VITE_API_URL is not a URL: ${value}`;
  }
  if (url.protocol !== 'https:') return `VITE_API_URL must start with https:// (it is ${value}).`;
  if (LOCAL_HOSTS.has(url.hostname)) return `VITE_API_URL points at the build machine (${value}).`;
  return null;
}

const value = (process.env.VITE_API_URL ?? '').trim();
const problem = problemWith(value);
if (problem) {
  console.error(problem);
  console.error('Set it to the ApiUrl output of the AWS stack, e.g. https://abc123.execute-api.ap-south-1.amazonaws.com');
  process.exit(1);
}
console.log(`The page will call the API at ${value}`);
