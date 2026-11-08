import https from "node:https";

export function downloadSource(url, redirects = 0) {
  return new Promise((resolve, reject) => {
    const request = https.get(url, (response) => {
      if (
        [301, 302, 303, 307, 308].includes(response.statusCode) &&
        response.headers.location &&
        redirects < 5
      ) {
        response.resume();
        resolve(
          downloadSource(
            new URL(response.headers.location, url).href,
            redirects + 1,
          ),
        );
        return;
      }

      if (response.statusCode !== 200) {
        response.resume();
        reject(
          new Error(`Source download failed: ${url}: ${response.statusCode}`),
        );
        return;
      }

      const chunks = [];
      let length = 0;

      response.on("data", (chunk) => {
        length += chunk.length;

        if (length > 256 * 1024 * 1024) {
          response.destroy(
            new Error("Source archive exceeds the 256 MiB limit"),
          );
        } else {
          chunks.push(chunk);
        }
      });

      response.once("error", reject);
      response.once("end", () => resolve(Buffer.concat(chunks)));
    });

    request.setTimeout(60000, () =>
      request.destroy(new Error(`Source download timeout: ${url}`)),
    );
    request.once("error", reject);
  });
}
