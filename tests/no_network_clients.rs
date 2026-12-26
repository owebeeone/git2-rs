//! What a build without the feature `https` has instead of libgit2's own network clients.
#![cfg(not(feature = "https"))]

use std::net::TcpListener;

/// It fails with a text of its own and contacts nobody.
#[test]
fn no_address_of_a_network_is_reached() {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    listener.set_nonblocking(true).unwrap();
    let port = listener.local_addr().unwrap().port();
    for scheme in ["http", "https", "git"] {
        let url = format!("{scheme}://127.0.0.1:{port}/a.git");
        let mut remote = git2::Remote::create_detached(url.as_str()).unwrap();
        let error = remote.connect(git2::Direction::Fetch).unwrap_err();
        println!("{scheme}: {error}");
        assert!(!error.message().is_empty());
        let nobody = listener.accept().map(drop).unwrap_err();
        assert_eq!(nobody.kind(), std::io::ErrorKind::WouldBlock, "{scheme}");
    }
}
