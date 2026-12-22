/* Addresses the browser itself opens, such as a download: the generated client's, under the prefix `apiFetch` adds to
 * its own requests. */

import { apiPrefix } from "@basis/ui";

import { getDownloadProposalsUrl, getDownloadSnapshotUrl } from "#api/client.ts";
import type { DownloadProposalsParams } from "#api/client.ts";

/** The proposals that match `params`, whole, as CSV. */
function proposalsCsvHref(runId: number, params: DownloadProposalsParams): string {
  return `${apiPrefix}${getDownloadProposalsUrl(runId, params)}`;
}

/** The saved run as one JSON file. */
function snapshotHref(runId: number): string {
  return `${apiPrefix}${getDownloadSnapshotUrl(runId)}`;
}

export { proposalsCsvHref, snapshotHref };
