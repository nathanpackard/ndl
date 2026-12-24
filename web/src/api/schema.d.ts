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
      /** which open image this is */
      id: string;
      name: string;
      /** changes whenever the image's pixels do */
      revision: number;
      /** whether it is the image the menus act on */
      current: boolean;
      /** whether there's an earlier volume to go back to */
      undo: boolean;
    };
    ImageEntry: {
      id: string;
      name: string;
      shape: number[];
      dtype: string;
      bytes: number;
      color: boolean;
      current: boolean;
      revision: number;
      undo: boolean;
    };
    Images: { current: string; images: components["schemas"]["ImageEntry"][] };
    NewName: { name: string };
    Step:
      | { op: "sphere"; size?: number; noise?: number }
      | { op: "gaussian_blur"; sigma?: number }
      | { op: "median_filter"; radius?: number }
      | { op: "threshold"; value?: number }
      /** `second` is the id of another open image: the one a comparing function (or a script's `reference`) uses */
      | { op: "python"; title?: string; code: string; second?: string | null }
      | { op: "run"; name: string; values?: Record<string, string>; second?: string | null };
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
type ById = { parameters: { path: { id: string } } };

export interface paths {
  "/api/volume": { get: Info };
  "/api/volume/data": { get: { responses: { 200: { content: { "application/octet-stream": unknown } } } } };
  "/api/volume/options": { get: Json<components["schemas"]["Options"]> };
  "/api/volume/operations": { get: Json<components["schemas"]["OperationGroup"][]> };
  "/api/volume/step": { post: Info & { requestBody: { content: { "application/json": components["schemas"]["Step"] } } } };
  "/api/volume/undo": { post: Info };
  "/api/images": { get: Json<components["schemas"]["Images"]> };
  "/api/images/{id}": { get: Info & ById };
  "/api/images/{id}/data": { get: { responses: { 200: { content: { "application/octet-stream": unknown } } } } & ById };
  "/api/images/{id}/current": { post: Json<components["schemas"]["Images"]> & ById };
  "/api/images/{id}/rename": { post: Json<components["schemas"]["Images"]> & ById & { requestBody: { content: { "application/json": components["schemas"]["NewName"] } } } };
  "/api/images/{id}/duplicate": { post: Json<components["schemas"]["Images"]> & ById };
  "/api/images/{id}/close": { post: Json<components["schemas"]["Images"]> & ById };
  "/api/images/{id}/undo": { post: Json<components["schemas"]["Images"]> & ById };
}
