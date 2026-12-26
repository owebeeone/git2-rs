/*
 * Built in place of libgit2's clients for http://, https:// and git:// when the
 * feature `https` is off. libgit2 still knows the three names; each fails here.
 */

#include "common.h"

#include "git2/sys/transport.h"
#include "transports/http.h"

bool git_http__expect_continue = false;

static int no_client(git_smart_subtransport **out)
{
	*out = NULL;
	git_error_set(GIT_ERROR_NET, "this build of libgit2 has no network client of its own");
	return -1;
}

int git_smart_subtransport_http(git_smart_subtransport **out, git_transport *owner, void *param)
{
	GIT_UNUSED(owner);
	GIT_UNUSED(param);
	return no_client(out);
}

int git_smart_subtransport_git(git_smart_subtransport **out, git_transport *owner, void *param)
{
	GIT_UNUSED(owner);
	GIT_UNUSED(param);
	return no_client(out);
}
