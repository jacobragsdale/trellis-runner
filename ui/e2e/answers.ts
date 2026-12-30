/* The API's answers, as its document describes them. A test reads one through its schema, so an answer the document does
 * not allow fails there. They come from the generated files themselves, since `src/api/client.ts` also brings the app's
 * hooks and the kit, which Node cannot load. */

export {
  Health,
  ModelDetail,
  OrderPage,
  ProposalPage,
  RunDetail,
  RunPage,
  ReleaseCheckList,
  ReleaseRecord,
  RunReceipt,
  StateBefore,
} from "#api/generated/model/index.ts";
export type { ModelDetailOutput, RunDetailOutput, RunRequest } from "#api/generated/model/index.ts";
