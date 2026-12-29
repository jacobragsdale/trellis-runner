/* The lab uses HTTP authentication from the Rust service. The UI makes no second sign-in request.
 *
 * PORT: switch to windowsSignIn({ tokenUrl: ... }) at work, with the firm's token endpoint, once the API checks the
 * token it brings. */

import { anonymousSignIn } from "@basis/ui";
import type { SignIn } from "@basis/ui";

const signIn: SignIn = anonymousSignIn();

export { signIn };
