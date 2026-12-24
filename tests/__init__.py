

def current_data(client):
    """The current image in the viewer's binary format, as the page reads it (by its id)."""
    return client.get(f"/api/images/{client.get('/api/volume').json()['id']}/data").content
