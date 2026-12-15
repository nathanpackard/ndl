// The app's own API (server/workspace.py), as the app-server toolkit's client sees it. Written by hand:
// keep it in step with the server's models.
export interface components {
  schemas: {
    VolumeInfo: {
      /** slowest-moving axis first */
      shape: number[];
      dtype: string;
      min: number;
      max: number;
      mean: number;
      history: string[];
      /** whether ndl's filters can run */
      engine: boolean;
      /** whether Python can be run, sandboxed */
      python: boolean;
      /** what the last Python run printed */
      output: string;
      /** whether the last axis is red, green and blue */
      color: boolean;
      /** the second image's shape, if one is kept */
      reference: number[] | null;
      /** whether there's an earlier volume to go back to */
      undo: boolean;
    };
    Step:
      | { op: "sphere"; size?: number; noise?: number }
      | { op: "gaussian_blur"; sigma?: number }
      | { op: "median_filter"; radius?: number }
      | { op: "threshold"; value?: number }
      | { op: "python"; title?: string; code: string }
      | { op: "run"; name: string; values?: Record<string, string> };
    Options: {
      groups: { title: string; example: string; functions: string[] }[];
      viewer: string[];
    };
    OperationGroup: {
      title: string;
      operations: {
        name: string;
        doc: string;
        note: string;
        reference: boolean;
        settings: { name: string; default: string; choices: string[] }[];
      }[];
    };
  };
}

type Json<T> = { responses: { 200: { content: { "application/json": T } } } };
type Info = Json<components["schemas"]["VolumeInfo"]>;

export interface paths {
  "/api/volume": { get: Info };
  "/api/volume/data": { get: { responses: { 200: { content: { "application/octet-stream": unknown } } } } };
  "/api/volume/options": { get: Json<components["schemas"]["Options"]> };
  "/api/volume/operations": { get: Json<components["schemas"]["OperationGroup"][]> };
  "/api/volume/step": { post: Info & { requestBody: { content: { "application/json": components["schemas"]["Step"] } } } };
  "/api/volume/undo": { post: Info };
  "/api/volume/reference": { post: Info };
}
