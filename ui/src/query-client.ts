/* The page's one query client, made here so that a route's loader can fetch what its page and its breadcrumb need
 * before either draws. BasisApp takes it in place of its own. */

import { createQueryClient } from "@basis/ui";

const queryClient = createQueryClient();

export { queryClient };
