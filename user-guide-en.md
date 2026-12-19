# User Guide — Document Anonymizer

🇬🇧 English | 🇫🇷 [Français](./guide-utilisateur-fr.md)

*Guide last updated: September 20, 2026*

This guide explains how to use the document anonymization application, from uploading a file to downloading the anonymized version.

## Overview

The application detects and redacts personal or sensitive information in a document — PDF, Word (.docx), CSV, or image (PNG/JPEG) — with a **mandatory** human review step before the final file is generated: no document can be downloaded without a user's explicit approval.

## 1. Log in

Go to the application's address and sign in with your professional credentials (SSO).

![oauth](Screens/oauth_lab.png)

Here, it's keycloak for this lab:

![keycloak](Screens/keycloak_lab.png)

## 2. Upload a document

On the home screen, click "Choose a file" or drag and drop your document into the drop zone. Accepted formats are: PDF, Word (.docx), CSV, and image (PNG/JPEG/JPG). 

![start](Screens/start.png)

## 3. Review and approve the detected zones (mandatory human review)

Once the document has been analyzed, the personal information detected automatically appears highlighted (zones on the preview for a PDF or image, highlighted items in the text for a DOCX or CSV). Click a zone to exclude it from redaction if it was detected by mistake. This step is not optional: automatic detection is never guaranteed to be exhaustive, so a human must review and explicitly approve the result before the document can be generated. 

![doc](Screens/doc_ex.png)

![result](Screens/result.png)

You do not want to anonymize this document after all? Click "Cancel this document": it is deleted without being anonymized and you can
upload another one right away. A document neither validated nor cancelled is deleted automatically after a few minutes.

## 4. Add a zone manually (PDF and images only)

For PDF and image documents, if a piece of sensitive information was not detected automatically, turn on "manual add" mode in the toolbar, then draw a rectangle directly on the document over the area to hide. Click an added zone to remove it. This feature is **not available** for Word (.docx) and CSV files, which rely solely on automatic detection and manual exclusion. 

![manual](Screens/manual.png)

## 5. Generate and download the anonymized document

Once the review is complete, click "Validate" to explicitly confirm the content and generate the final document. The anonymized file is available for download for a limited time (a few minutes) — download it right away. 

![results](Screens/result2.png)

## Common error messages

- File rejected: only PDF, DOCX, CSV, PNG, and JPEG formats are accepted.
- Too many attempts: a short delay applies if several documents are sent in quick succession.
- File expired: if the download wasn't done in time, the process needs to be restarted from the beginning.
- Too many pending documents: each user can have at most 3 documents pending review (default value). Validate or cancel the ones you
  opened, or wait for them to expire; the message gives the delay. A document whose page you closed can no longer be cancelled: it
  expires on its own.
- Request refused ("it does not come from the application"): uploads must be made from the application's own pages; reload the home page
- "Page N could not be read reliably": a scanned or photographed page of a PDF could not be read reliably (a blurred, dark, too small
  or crooked photo). The document is not processed. Take the photo again, flat, sharp and well lit, or use a scanner. A page that was
  read is always flagged as scanned: check the preview carefully.
- Image without readable text (a blurred photo, or a photo of a person, of an object): the review page asks you to tick "No readable
  text detected. obfusk8 detects neither faces nor visual elements. I confirm I have checked this image." before generating the file.
  Check the image and mask by hand what must be (faces, signatures…); the confirmation is logged.
- "Document too long to be analyzed within the time limit": split the PDF into several shorter documents and process them one after
  the other.
  and try again.
