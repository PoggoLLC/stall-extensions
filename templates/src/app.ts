import type { StallExtension } from "@use-stall/types";
import { LOOK_UP } from "./look-up";

const app: StallExtension = {
  pages: [
    {
      index: false,
      id: "template-page",
      ui: "template_page",
    },
  ],
  lookup: LOOK_UP,
  handlers: {},
};

export default app;
