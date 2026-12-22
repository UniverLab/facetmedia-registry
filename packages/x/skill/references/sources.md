# x sources

One row per source the skill text relies on, with the URL, maintainer and
licence as the research report states them, and what was taken from it.

| Source | Maintainer | Licence | Taken |
| --- | --- | --- | --- |
| https://docs.x.com/x-api/getting-started/pricing | X Corp | none stated (docs.x.com, facts only, no wording taken) | The facts that a post costs $0.015, a post carrying a URL costs $0.200, a post read costs $0.005 per resource, a user read costs $0.010 per resource, credits are bought upfront in the Developer Console, and a refused run with no other change means the credits ran out. |
| https://docs.x.com/fundamentals/counting-characters | X Corp | none stated (docs.x.com, facts only, no wording taken) | The facts that posts hold 280 weighted characters, most characters count once, emoji and CJK count twice, one emoji sequence counts once, text is normalized to NFC, every URL wrapped by t.co counts as 23 whatever its length, and media counts as zero. |
| https://docs.x.com/x-api/posts/create-post | X Corp | none stated (docs.x.com, facts only, no wording taken) | The facts that a post is created with POST /2/tweets carrying text, media ids and a reply reference, a post may carry up to four photos, one animated GIF or one video, and the answer carries the post id. |
| https://docs.x.com/x-api/posts/get-posts-by-ids | X Corp | none stated (docs.x.com, facts only, no wording taken) | The facts that posts are read back with GET /2/tweets by ids with text and attachments fields, which is how the read-back checks text and media count, and that the returned text carries t.co links and may append a media link, which is why URLs are left out before comparing. |
| https://docs.x.com/x-api/posts/retweets/introduction | X Corp | none stated (docs.x.com, facts only, no wording taken) | The facts that a plain repost is created with POST /2/users/:id/retweets carrying the target tweet_id, and that the answer names whether the repost was kept, which is how a repost whose answer holds no id falls back to the recent-posts lookup. |
| https://docs.x.com/x-api/posts/timelines/introduction | X Corp | none stated (docs.x.com, facts only, no wording taken) | The facts that recent posts are read with GET /2/users/:id/tweets with max_results and tweet.fields of referenced_tweets, which is how the lookup finds the repost pointing at the target, and how the read-back checks a repost references its target as retweeted or quoted. |
| https://docs.x.com/x-api/media/quickstart/media-upload-chunked | X Corp | none stated (docs.x.com, facts only, no wording taken) | The facts that a v2 chunked upload runs POST /2/media/upload/initialize with a JSON body of media_category, media_type and total_bytes, APPEND per indexed chunk, FINALIZE, and then the STATUS read until a video or GIF is ready; alt text rides the v2 media metadata call. |
| https://docs.x.com/fundamentals/authentication/oauth-2-0/authorization-code | X Corp | none stated (docs.x.com, facts only, no wording taken) | The facts that a confidential client signs in with the Authorization Code flow with PKCE, that the browser opens the authorize address with response_type code, client_id, redirect_uri, scope, state and the S256 code challenge, and that the token endpoint takes HTTP Basic auth of the client pair. |
| https://docs.x.com/fundamentals/authentication/oauth-2-0/refresh-token | X Corp | none stated (docs.x.com, facts only, no wording taken) | The facts that an expired access token is renewed by trading the refresh token at the same token endpoint with grant_type refresh_token, and that every answer carrying a new refresh token stores it. |
| https://docs.x.com/fundamentals/authentication/oauth-2-0/user-context | X Corp | none stated (docs.x.com, facts only, no wording taken) | The facts that the app is set up as Web App, Automated App or Bot, that the redirect URL is registered in its User authentication settings, and that the Client ID and Client Secret are the OAuth 2.0 keys in its Keys and Tokens tab. |

## Craft references

Hook and repurposing guidance in this skill was informed by the
[marketingskills social skill](https://github.com/coreyhaines31/marketingskills/tree/main/skills/social)
(MIT licence, no wording copied), adapted in facetMedia's own voice.
