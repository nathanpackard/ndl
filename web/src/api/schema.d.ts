// The app's own API (server/workspace.py), as the app-server toolkit's client sees it. Written by hand:
// keep it in step with the server's models.
export interface components {
  schemas: {
    VolumeInfo: {
      /** slowest-moving axis first */
      shape: number[];
      min: number;
      max: number;
      mean: number;
      history: string[];
      /** whether ndl's filters can run */
      engine: boolean;
      /** whether Python can be run, sandboxed */
      python: boolean;
      /** what the last Python run printed */
      output?: string;
    };
    Step:
      | { op: "sphere"; size?: number; noise?: number }
      | { op: "gaussian_blur"; sigma?: number }
      | { op: "median_filter"; radius?: number }
      | { op: "threshold"; value?: number }
      | { op: "python"; title?: string; code: string };
  };
}

export interface paths {
  "/api/volume": {
    get: { responses: { 200: { content: { "application/json": components["schemas"]["VolumeInfo"] } } } };
  };
  "/api/volume/data": {
    get: { responses: { 200: { content: { "application/octet-stream": string } } } };
  };
  "/api/volume/step": {
    post: {
      requestBody: { content: { "application/json": components["schemas"]["Step"] } };
      responses: { 200: { content: { "application/json": components["schemas"]["VolumeInfo"] } } };
    };
  };
}
