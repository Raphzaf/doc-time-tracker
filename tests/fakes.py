"""Faux clients Google : mêmes appels chaînés que googleapiclient (.list(...).execute()), sans réseau."""


class Req:
    def __init__(self, resp=None, error=None):
        self.resp, self.error = resp, error

    def execute(self, num_retries=0):
        if self.error:
            raise self.error
        return self.resp


class FakeDrive:
    def __init__(self, files):
        self._files = files

    def files(self):
        return self

    def permissions(self):
        return self

    def list(self, **kw):
        if "fileId" in kw:
            return Req({"permissions": []})
        return Req({"files": self._files})


class FakeReports:
    """Renvoie les activités en deux pages pour tester la pagination."""
    def __init__(self, pages, error=None):
        self.pages, self.error, self.calls = pages, error, []

    def activities(self):
        return self

    def list(self, **kw):
        self.calls.append(kw)
        if self.error:
            return Req(error=self.error)
        return Req({"items": self.pages[0]}) if self.pages else Req({"items": []})

    def list_next(self, req, resp):
        i = next(i for i, p in enumerate(self.pages) if p is resp["items"])
        return Req({"items": self.pages[i + 1]}) if i + 1 < len(self.pages) else None


class FakeDirectory:
    def __init__(self, users):
        self._users = users

    def users(self):
        return self

    def list(self, **kw):
        return Req({"users": self._users})


class FakeActivity:
    def __init__(self, activities, error=None):
        self._acts, self.error, self.bodies = activities, error, []

    def activity(self):
        return self

    def query(self, body):
        self.bodies.append(dict(body))
        return Req(error=self.error) if self.error else Req({"activities": self._acts})
