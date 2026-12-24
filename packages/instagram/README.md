# instagram

Publishes one image to the lab's Instagram professional account through the Instagram API with Instagram Login. It also signs in and checks the stored access token; reels and carousels follow in a later release. The package uses the lab's own Meta app and keys, and it is stdlib only.

The account must be a professional (business or creator) account. Store the two secrets with `facet secret set instagram access-token` (generated in the Meta App Dashboard) and `facet auth login instagram` (renews the token and stores its expiry). A real post also needs the five `storage-*` secrets for the private bucket that stages the JPEG for Meta.
