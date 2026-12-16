// All wording of the Kenali app, in one place so that it is easy to edit.
// The object below is strict JSON (tests/test_ui_files.py parses it), so keep the quotes and no trailing commas.
// {n}, {pct}, {code} and similar are filled in by the code.
export const STRINGS = {
  "app": {
    "name": "Kenali",
    "tagline": "Know the wildlife around you",
    "logoLabel": "Kenali leaf logo"
  },
  "tabs": {
    "scan": "Scan",
    "species": "Species",
    "map": "Map",
    "history": "History",
    "signIn": "Sign in",
    "alerts": "Alerts"
  },
  "titles": {
    "scan": "Scan",
    "species": "Species guide",
    "map": "Sightings map",
    "history": "History",
    "about": "About Kenali",
    "signIn": "Sign in",
    "alerts": "Alerts"
  },
  "splash": {
    "skip": "Tap to skip",
    "label": "Kenali is starting"
  },
  "nav": {
    "label": "Main menu",
    "about": "About Kenali",
    "skip": "Skip to the content"
  },
  "scan": {
    "heading": "Identify an animal",
    "intro": "Take a clear photo of the whole animal. Kenali compares it with the species it knows.",
    "takePhoto": "Take a photo",
    "gallery": "Choose from gallery",
    "changePhoto": "Change photo",
    "photoAlt": "The photo you chose",
    "closeCamera": "Close camera",
    "capture": "Capture",
    "cameraLive": "Camera view",
    "identify": "Identify",
    "readying": "Preparing your photo...",
    "identifying": "Identifying...",
    "photoTip": "Fill the frame and avoid backlight.",
    "tipLabel": "Tip",
    "tips": [
      "A side view often works best.",
      "Keep the whole animal in the frame.",
      "Good light helps. Try not to shoot into the sun.",
      "Hold still for a moment, so the photo is sharp.",
      "Move closer if the animal looks small.",
      "Please keep a safe distance from wild animals."
    ],
    "location": {
      "title": "Share my location",
      "sub": "For this photo only",
      "explain": "Off by default. If you switch it on, your location goes with this one photo, and the switch turns itself off afterwards.",
      "why": "Why?",
      "whyText": "Knowing where an animal was seen helps conservation groups, most of all for threatened species. Only people the project has checked can see the exact spot. Everyone else sees an area about 11 km wide, or nothing at all.",
      "asking": "Asking for your location...",
      "ready": "Location ready. It will be sent with this photo only.",
      "denied": "Location was not shared. You can still identify the animal.",
      "unsupported": "This browser cannot share a location."
    },
    "offline": {
      "banner": "You are offline. Your photos are saved on this phone and sent when the connection returns.",
      "queueTitle": "Waiting to send",
      "waitingOne": "1 scan waiting to send",
      "waitingMany": "{n} scans waiting to send",
      "sendNow": "Send now",
      "sentOne": "1 waiting photo was sent.",
      "sentMany": "{n} waiting photos were sent.",
      "rejected": "A waiting photo could not be read and was removed.",
      "queuedAlt": "A photo waiting to be sent"
    },
    "saved": "Your photo is saved on this phone. It will be sent when the connection returns.",
    "saveFailed": "The photo could not be saved for later. Please try again."
  },
  "errors": {
    "server": "Kenali could not be reached right now.",
    "photo": "That file could not be read as a photo. Please try another one.",
    "tooLarge": "That photo is too large. Please try a smaller one.",
    "other": "Something went wrong. Please try again."
  },
  "confidence": {
    "very": "Very confident",
    "fair": "Fairly confident",
    "unsure": "Not sure",
    "ring": "{pct} percent, {word}"
  },
  "status": {
    "codes": {
      "EX": {
        "name": "Extinct",
        "meaning": "No individuals are left."
      },
      "EW": {
        "name": "Extinct in the wild",
        "meaning": "It survives only in captivity."
      },
      "CR": {
        "name": "Critically endangered",
        "meaning": "Faces an extremely high risk of extinction in the wild."
      },
      "EN": {
        "name": "Endangered",
        "meaning": "Faces a very high risk of extinction in the wild."
      },
      "VU": {
        "name": "Vulnerable",
        "meaning": "Faces a high risk of extinction in the wild."
      },
      "NT": {
        "name": "Near threatened",
        "meaning": "Close to qualifying as threatened, or likely to qualify soon."
      },
      "LC": {
        "name": "Least concern",
        "meaning": "Not at risk of extinction in the wild at present."
      },
      "DD": {
        "name": "Data deficient",
        "meaning": "There is not enough information to judge its risk."
      },
      "NE": {
        "name": "Not evaluated",
        "meaning": "It has not been assessed yet."
      }
    },
    "unknown": {
      "name": "Status not available",
      "meaning": "We do not have a conservation status for this animal yet."
    },
    "codeLine": "IUCN category code: {code}"
  },
  "correction": {
    "button": "This is wrong",
    "title": "What is it really?",
    "help": "Choose the species you think is right. Your answer is saved with this scan. It does not change this result.",
    "label": "Species",
    "pick": "Choose a species",
    "save": "Save my answer",
    "saving": "Saving...",
    "cancel": "Cancel",
    "saved": "Thank you. Your answer was saved with this scan.",
    "needSpecies": "Please choose a species first.",
    "same": "That is the species Kenali gave. Please choose a different one.",
    "tooOld": "This scan is more than a day old, so it can no longer be corrected.",
    "limit": "This scan already has the most answers it can take.",
    "tooMany": "Too many answers from this connection. Please try again later.",
    "unavailable": "Answers cannot be saved on this server right now.",
    "failed": "Your answer could not be saved. Please try again.",
    "noList": "The species list could not be loaded. Please try again."
  },
  "result": {
    "close": "Close",
    "scanAnother": "Scan another",
    "heroAlt": "Your photo",
    "likely": "Likely {name}, {level} confidence",
    "levelHigh": "high",
    "levelMedium": "medium",
    "statusLabel": "Conservation status",
    "threatenedNote": "This is a threatened species, so this sighting is eligible for a conservation alert.",
    "threatenedNoSave": "This is a threatened species, but this server is not saving scans, so no alert was recorded.",
    "locationUsed": "A location was attached to this photo, as you chose.",
    "sections": {
      "about": "About this animal",
      "habitat": "Where it lives",
      "diet": "What it eats",
      "tellApart": "Telling it apart",
      "learn": "Learn more",
      "details": "Details"
    },
    "tellApartWho": "Its closest look-alike here is {who}.",
    "links": {
      "iucn": "IUCN Red List (opens in a new tab)",
      "inaturalist": "iNaturalist (opens in a new tab)"
    },
    "model": "Model version: {v}",
    "noInfo": "There is no extra information about this species yet."
  },
  "unsure": {
    "title": "Not sure yet",
    "noAlert": "No alert was sent.",
    "message": "Kenali could not confirm this animal. Try a closer photo, side-on, in good light.",
    "whyTitle": "Why we are unsure",
    "tipTitle": "A tip for the next photo",
    "matchesTitle": "Possible matches",
    "notConfirmed": "These are not confirmed identifications.",
    "retake": "Retake photo",
    "chooseOther": "Choose another photo",
    "fallbackWhy": "The best guess is only {pct} likely, and Kenali needs at least {need} to confirm a species.",
    "fallbackTip": "Get closer, keep the whole animal in view, and photograph it from the side in good light."
  },
  "update": {
    "ready": "A new version of Kenali is ready.",
    "reload": "Reload"
  },
  "guide": {
    "heading": "Species guide",
    "intro": "The animals Kenali can recognise. Tap one to read about it.",
    "searchLabel": "Search by name",
    "searchPlaceholder": "Search by name",
    "statusLabel": "Conservation status",
    "groupLabel": "Animal group",
    "status": {
      "all": "All",
      "threatened": "Threatened",
      "other": "Other"
    },
    "groups": {
      "Mammals": "Mammals",
      "Birds": "Birds",
      "Reptiles": "Reptiles"
    },
    "groupOne": {
      "Mammals": "Mammal",
      "Birds": "Bird",
      "Reptiles": "Reptile"
    },
    "groupLine": "Animal group: {group}",
    "countOne": "1 species",
    "count": "{n} species",
    "emptyTitle": "No species match",
    "emptyText": "Try a different word, or clear the filters.",
    "clearFilters": "Clear filters",
    "loading": "Loading the guide...",
    "error": "The species guide could not be loaded. Check your connection and try again.",
    "retry": "Try again",
    "open": "Read about {name}",
    "sectionAbout": "About this animal",
    "photoAlt": "A photo of {name}",
    "creditLink": "Photo credit (opens in a new tab)"
  },
  "history": {
    "heading": "History",
    "foundTitle": "Species you've found",
    "foundOf": "{n} of {total}",
    "foundOne": "{n}",
    "foundDevice": "Counted on this device, from the species Kenali confirmed for you. Clearing the history clears it.",
    "foundAccount": "Counted from your account, from the scans you made while signed in.",
    "foundNone": "No confirmed species yet. Identify an animal and it is added here.",
    "foundShow": "Show the species",
    "deviceNote": "Your history and the photos in it stay on this device. They are never sent to a server.",
    "keepNote": "Kenali keeps the last {n} photos you identified.",
    "emptyTitle": "Nothing here yet",
    "emptyText": "Photos you identify will appear here, with a small copy of each photo.",
    "clear": "Clear history",
    "clearAsk": "Remove everything from this device?",
    "clearYes": "Yes, clear it",
    "clearNo": "Keep it",
    "cleared": "History cleared.",
    "notSure": "Not sure yet",
    "closest": "Closest guess: {name}",
    "line": "{word}, {pct}",
    "thumbAlt": "A small copy of the photo",
    "noThumb": "No photo",
    "unavailable": "History could not be read on this device.",
    "openSpecies": "Read about this animal",
    "openEntry": "Open this entry",
    "sheetPhotoSwitch": "Which photo to show",
    "yourPhoto": "Your photo",
    "speciesPhoto": "Species photo",
    "yourPhotoAlt": "The photo you submitted",
    "speciesPhotoAlt": "A photo of {name}",
    "notKept": "The full photo was not kept for this entry. Only the small copy is here.",
    "dateLine": "Identified on {date}",
    "noAlertSent": "No alert was sent.",
    "unconfirmedNote": "Kenali was not sure about this photo, so it gave no confirmed name and sent no alert."
  },
  "about": {
    "heading": "About Kenali",
    "intro": "Kenali helps you recognise wildlife from a photo, and helps conservation groups hear about threatened animals.",
    "howTitle": "How Kenali works",
    "how": [
      "You take or choose one photo of an animal.",
      "The photo goes to the Kenali server, which compares it with the species it was trained on.",
      "You get a species name and a confidence score. If Kenali is not sure, it says so and gives the reasons.",
      "If a threatened species is confirmed, the sighting can become an alert for conservation contacts that the project has checked."
    ],
    "confidenceTitle": "What the confidence means",
    "confidenceText": "The confidence score is calibrated, which means it is adjusted to match how often Kenali is right. A higher number means a safer answer.",
    "confidenceWords": [
      {
        "word": "Very confident",
        "text": "85 percent or more."
      },
      {
        "word": "Fairly confident",
        "text": "Above the level Kenali needs before it names a species."
      },
      {
        "word": "Not sure",
        "text": "Below that level. Kenali shows an unconfirmed result and sends no alert."
      }
    ],
    "statusTitle": "What the status words mean",
    "statusText": "These words come from the IUCN Red List, the main world list of threatened species.",
    "privacyTitle": "Our privacy promise",
    "privacy": [
      "Your location is off unless you switch it on, and it applies to one photo at a time.",
      "By default the server does not keep your photos.",
      "Only conservation contacts that the project has checked can see the exact place of a threatened animal. Everyone else sees an area about 11 km wide, or nothing.",
      "Your history, and the photos in it, stay on this device."
    ],
    "limitsTitle": "What Kenali cannot do",
    "limitsText": "Kenali knows only the species in the guide. It looks at one photo at a time, not video. A blurry photo, a hidden animal or a species outside the guide can give an unconfirmed result.",
    "creditsTitle": "Photo credits",
    "creditsText": "The animal photos in the species guide are shared on iNaturalist by the people who took them, under Creative Commons licences. Each photo is credited to its observer and links to the observation. The licence shown is the observation licence from the iNaturalist export. The photos are served from iNaturalist's open data set.",
    "creditsAll": "All photo credits",
    "creditsLoading": "Loading the credits...",
    "creditsError": "The credits could not be loaded. Check your connection and try again.",
    "creditsNone": "No species photos are in the guide yet.",
    "creditsItem": "{name}: {credit}",
    "projectTitle": "About the project",
    "projectText": "Kenali is a final year project at APU (TP077707). It supports UN Sustainable Development Goal 15, Life on Land. The model learned from photos shared on iNaturalist under open licences."
  },
  "map": {
    "intro": "Where Kenali confirmed a species in the last 30 days. Each square is about 11 km wide and the number is how many sightings fell in it, so no exact place is shown.",
    "speciesLabel": "Species",
    "allSpecies": "All species",
    "exactLabel": "Also show the exact places of my alerts",
    "exactLabelAdmin": "Also show the exact places of alerts (admin)",
    "exactNote": "Dots are exact places. Only you can see them, and each time you look it is written to the audit log.",
    "loading": "Loading the map...",
    "error": "The map could not be loaded. Check your connection and try again.",
    "retry": "Try again",
    "emptyTitle": "No sightings yet",
    "emptyText": "No confirmed sighting with a shared location in the last 30 days for this choice.",
    "countOne": "1 sighting in {squares}",
    "count": "{n} sightings in {squares}",
    "squaresOne": "1 square",
    "squares": "{n} squares",
    "mapLabel": "Map of sightings as grid squares. The list below gives the same squares as text.",
    "squareLabel": "Square {lat} {lon}: {n} sightings",
    "squareLabelOne": "Square {lat} {lon}: 1 sighting",
    "pick": "Tap a square to read it.",
    "listTitle": "Squares as a list",
    "place": "{lat}, {lon}",
    "legend": "Darker squares have more sightings.",
    "credit": "Map data: Natural Earth",
    "exactCount": "{n} exact places of your alerts are shown.",
    "exactDot": "Exact place of an alert: {lat}, {lon}"
  },
  "account": {
    "signedOutTitle": "For conservation contacts",
    "signedOutText": "This page is for scientists, conservation groups, vets and rangers that the project has checked. They receive an alert when a threatened species is confirmed.",
    "noAccount": "You do not need an account to identify animals, browse the guide or keep a history.",
    "choiceTitle": "Log in or create an account",
    "logInButton": "Log in",
    "createButton": "Create account",
    "back": "Back",
    "orCreate": "Or create an account instead",
    "orLogIn": "Or log in instead",
    "signInTitle": "Log in",
    "signInHelp": "Use the email and password you registered with. Your email is only your login name: Kenali never sends email.",
    "emailLabel": "Email",
    "passwordLabel": "Password",
    "showPassword": "Show password",
    "hidePassword": "Hide password",
    "emailInvalid": "Please enter an email like name@example.org.",
    "openAdmin": "Open admin page",
    "openReviewer": "Open reviewer page",
    "checking": "Checking...",
    "invalid": "Wrong email or password. Please try again.",
    "tooMany": "Too many attempts. Please wait a few minutes and try again.",
    "inactive": "This account is not active. Please contact the project owner.",
    "sessionEnded": "Your session has ended. Please log in again.",
    "unavailable": "Accounts are not available on this server right now.",
    "registerTitle": "Create a contact account",
    "registerHelp": "Scientists, conservation organisations, vets and rangers can register. The project owner checks every registration by hand. Until then your account is pending and you receive no alerts. Your email is only your login name: no email is sent.",
    "name": "Name",
    "organisation": "Organisation",
    "role": "Type of organisation",
    "roles": {
      "scientist": "Scientist",
      "ngo": "Conservation organisation (NGO)",
      "vet": "Vet",
      "ranger": "Ranger"
    },
    "email": "Email",
    "password": "Password",
    "passwordHint": "At least 10 characters.",
    "sending": "Sending...",
    "registered": "Thank you. Your registration was received. It stays pending until the project owner has approved it. You can log in now to see its status. No email is sent.",
    "registerInvalid": "Please fill in every box, check the email address and use a password of at least 10 characters.",
    "registerUnavailable": "Registration is not available on this server right now.",
    "registerTooMany": "Too many registrations from this connection. Please try again later.",
    "pendingTitle": "Waiting for approval",
    "pendingText": "Your registration has not been approved yet. You will see alerts here once the project owner has approved it.",
    "verifiedBadge": "Verified contact",
    "adminText": "You are signed in as the project admin.",
    "visitorText": "This is a visitor account. Alerts are for approved conservation contacts.",
    "reviewerText": "You are signed in as a reviewer.",
    "changeTitle": "Choose a new password",
    "changeText": "Please replace your temporary password before you continue.",
    "currentLabel": "Current password",
    "newLabel": "New password",
    "changeButton": "Save new password",
    "changeFailed": "The current password is wrong, or the new one is too short or the same as the old one.",
    "alertsTitle": "Your alerts",
    "signedInAs": "Signed in as {name}, {org}.",
    "signOut": "Sign out",
    "signedOutNow": "You are signed out.",
    "refresh": "Refresh",
    "countOne": "1 alert",
    "count": "{n} alerts",
    "emptyTitle": "No alerts yet",
    "emptyText": "When a threatened species is confirmed, the sighting will appear here.",
    "newBadge": "New",
    "unreadCount": "{n} new",
    "seen": "Seen {when}",
    "markSeen": "Mark as seen",
    "saving": "Saving...",
    "confidence": "Confidence {pct}",
    "exact": "Exact location: {lat}, {lon}",
    "noLocation": "No location was shared for this sighting.",
    "unknownSpecies": "Unknown species",
    "seenFailed": "Could not mark that alert as seen. Please try again.",
    "loadFailed": "Your alerts could not be loaded. Check your connection and try again.",
    "retry": "Try again",
    "exactNote": "Exact locations are shown only to verified contacts."
  }
};
