# gwz-libgit2-sys

Native bindings to [the libgit2 that GWZ uses](https://github.com/owebeeone/libgit2), with its
source. The Rust crate name stays `libgit2_sys`. It is a fork of
[`libgit2-sys`](https://crates.io/crates/libgit2-sys) for `gwz-git2`, with no promise of a stable
interface: other projects should use the original.

The version is that of `libgit2-sys` that it follows, and after the `+` that of libgit2.

Without the feature `https` it holds none of libgit2's own clients for `https://`, `http://` and
`git://`: such a remote then needs a transport that the caller gives.
