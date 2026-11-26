# Remote providers

By default every page is read on your own computer. A remote provider is
an alternative for scanned pages: the page image is sent to a hosted
service, using your own account and API key with that service, and the
text comes back. It is useful when your computer has no suitable graphics
card, or when you want a larger model than it can run.

## What is sent, and when

- Only scanned pages are sent. Pages that already contain real text are
  converted locally and never leave your computer.
- Each request carries one page image (or one region you drew) and a fixed
  transcription instruction. No file name, project name or other page.
- Nothing is sent until you pick a remote provider on the Extract tab and
  answer **Yes** to the prompt, which names the service, the host, the
  model and how many pages will go. You are asked before every run.
- The Extract tab always shows whether the selected engine is **Local** or
  **Remote**.
- The pages are then handled under that service's own terms. Check them
  before sending anything confidential.

## Setting one up

On the Extract tab, choose **Remote providers...**, pick a provider, fill
in the fields and **Save**. It then appears in the Engine list.

| Provider | What you enter |
|---|---|
| OpenAI-compatible server | The base URL, a model name, and a key if the server needs one. This covers any service that speaks the OpenAI chat API, and a llama-server running on another of your machines |
| OpenAI | A model name and your OpenAI key |
| Anthropic (Claude) | Your Anthropic key. The model defaults to `claude-opus-5-5` and can be changed |
| Mistral OCR | Your Mistral key |

With Claude, a page the model declines is retried automatically on another
Claude model. The page's details record which model actually read it.

### Using a server on your own network

For the OpenAI-compatible provider, a URL must start with `https://`,
with two exceptions: an address on this computer (`http://localhost` or
`http://127.0.0.1`), and, if you tick **Allow unencrypted http to an
address on my local network**, a private IP address such as
`http://192.168.1.20:8080/v1`. Use the IP address, not a host name.

## Your API key

- The key is stored in your operating system's credential store, never in
  a settings file or a project.
- If your system has no credential store, the dialog says so and the key
  is kept only until you close the app.
- A key is tied to the address it was entered for. Change the server
  address and the key is discarded, so it cannot be sent to a different
  host by mistake.
- **Remove this provider** deletes the saved settings and the key.

## Differences from local extraction

- "Retry (higher repeat penalty)" on the Review tab is unavailable; hosted
  services do not offer that control.
- A page the service cut short at its output limit is flagged for review.
  Re-extract it, or annotate it into smaller regions.
- A rejected key stops the run at once instead of failing page after page.
- Usage is billed by the service to your account.
