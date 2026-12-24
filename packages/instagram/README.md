# instagram

Publishes to the lab's Instagram professional account through the Instagram API with Instagram Login. This release signs in and checks the stored access token; posting follows in a later release. The package uses the lab's own Meta app and keys, and it is stdlib only.

The account must be a professional (business or creator) account. Store the two secrets with `facet secret set instagram access-token` (generated in the Meta App Dashboard) and `facet auth login instagram` (renews the token and stores its expiry).
