// MaxKit re-exports MaxKitShare, so the apps keep importing MaxKit
// alone. The share types live only in MaxKitShare; MaxKit must not
// copy them (task 444).
@_exported import MaxKitShare
